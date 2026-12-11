package main

import (
	"bytes"
	"crypto/subtle"
	"io"
	"net"
	"net/http"
	"net/netip"
	"strconv"
	"time"

	"tailscale.com/tsnet"
)

const (
	roomPort           = "38771"
	bridgeAuth         = "X-Watch-Party-Bridge"
	roomHost           = "X-Watch-Party-Host"
	maxRoomBody        = 8192
	maxTorrentResponse = 6 * 1024 * 1024
	maxSubtitleBody    = 512 * 1024
)

var (
	tailnetV4 = netip.MustParsePrefix("100.64.0.0/10")
	tailnetV6 = netip.MustParsePrefix("fd7a:115c:a1e0::/48")
)

func startRoomBridge(node *tsnet.Server, backendPort, token string) (int, func(), error) {
	if _, err := strconv.ParseUint(backendPort, 10, 16); err != nil {
		return 0, nil, err
	}
	private, err := node.Listen("tcp", ":"+roomPort)
	if err != nil {
		return 0, nil, err
	}
	loopback, err := net.Listen("tcp4", "127.0.0.1:0")
	if err != nil {
		private.Close()
		return 0, nil, err
	}

	localClient := roomClient(&http.Transport{}, 5*time.Second)
	tailnetClient := roomClient(node.HTTPClient().Transport, 8*time.Second)
	// Media limits the time to response headers instead of the duration of the film.
	localMedia := roomClient(&http.Transport{ResponseHeaderTimeout: 5 * time.Second, DisableCompression: true}, 0)
	tailnetMedia := roomClient(&http.Transport{
		DialContext: node.Dial, ResponseHeaderTimeout: 8 * time.Second, DisableCompression: true,
	}, 0)
	incoming := roomHandler(
		localClient, localMedia, token, "http://127.0.0.1:"+backendPort+"/api/rooms/peer",
	)
	outgoing := roomHandler(tailnetClient, tailnetMedia, token, "")
	privateServer := &http.Server{Handler: incoming, ReadTimeout: 5 * time.Second}
	go privateServer.Serve(private)
	localServer := &http.Server{Handler: outgoing, ReadTimeout: 5 * time.Second}
	go localServer.Serve(loopback)

	return loopback.Addr().(*net.TCPAddr).Port, func() {
		localServer.Close()
		privateServer.Close()
		tailnetClient.CloseIdleConnections()
		localClient.CloseIdleConnections()
		tailnetMedia.CloseIdleConnections()
		localMedia.CloseIdleConnections()
	}, nil
}

func roomHandler(commandClient, mediaClient *http.Client, token, localTarget string) http.Handler {
	mux := http.NewServeMux()
	for _, route := range []struct {
		path  string
		limit int64
		media bool
	}{
		{"/join", maxRoomBody, false},
		{"/playback", maxRoomBody, false},
		{"/torrent", maxTorrentResponse, false},
		{"/video", -1, true},
		{"/subtitle", maxSubtitleBody, true},
	} {
		handler := func(w http.ResponseWriter, r *http.Request) {
			client := commandClient
			if route.media {
				client = mediaClient
			}
			if localTarget != "" {
				relay(w, r, client, localTarget+route.path, token, route.limit, route.media)
				return
			}
			if subtle.ConstantTimeCompare([]byte(r.Header.Get(bridgeAuth)), []byte(token)) != 1 {
				http.Error(w, "Forbidden", http.StatusForbidden)
				return
			}
			address, err := netip.ParseAddr(r.Header.Get(roomHost))
			if err != nil || address.Zone() != "" || (!tailnetV4.Contains(address) && !tailnetV6.Contains(address)) {
				http.Error(w, "Invalid Tailscale address", http.StatusBadRequest)
				return
			}
			target := "http://" + net.JoinHostPort(address.String(), roomPort) + route.path
			relay(w, r, client, target, "", route.limit, route.media)
		}
		mux.HandleFunc("POST "+route.path, handler)
		if route.media {
			mux.HandleFunc("HEAD "+route.path, handler)
		}
	}
	return mux
}

func roomClient(transport http.RoundTripper, timeout time.Duration) *http.Client {
	return &http.Client{
		Transport: transport,
		Timeout:   timeout,
		CheckRedirect: func(*http.Request, []*http.Request) error {
			return http.ErrUseLastResponse
		},
	}
}

func relay(w http.ResponseWriter, r *http.Request, client *http.Client, target, token string, responseLimit int64, media bool) {
	body := http.MaxBytesReader(w, r.Body, maxRoomBody)
	defer body.Close()
	payload, err := io.ReadAll(body)
	if err != nil {
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(http.StatusBadRequest)
		_, _ = io.WriteString(w, `{"error":"The room request could not be read."}`)
		return
	}
	req, err := http.NewRequestWithContext(r.Context(), r.Method, target, bytes.NewReader(payload))
	if err == nil {
		req.Header.Set("Content-Type", "application/json")
		if token != "" {
			req.Header.Set(bridgeAuth, token)
		}
		if media {
			if value := r.Header.Get("Range"); value != "" {
				req.Header.Set("Range", value)
			}
		}
		var response *http.Response
		response, err = client.Do(req)
		if err == nil {
			defer response.Body.Close()
			w.Header().Set("Content-Type", response.Header.Get("Content-Type"))
			if media {
				// An oversized subtitle must not advertise a longer body than the bridge sends.
				if responseLimit >= 0 && response.ContentLength > responseLimit {
					http.Error(w, "Room media response is too large", http.StatusBadGateway)
					return
				}
				for _, key := range []string{"Accept-Ranges", "Content-Range", "Content-Length"} {
					if value := response.Header.Get(key); value != "" {
						w.Header().Set(key, value)
					}
				}
			}
			w.WriteHeader(response.StatusCode)
			if responseLimit < 0 {
				_, _ = io.Copy(w, response.Body)
			} else {
				_, _ = io.Copy(w, io.LimitReader(response.Body, responseLimit+1))
			}
			return
		}
	}
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(http.StatusBadGateway)
	_, _ = io.WriteString(w, `{"error":"Could not reach the host. Check that both apps are connected to the same tailnet."}`)
}
