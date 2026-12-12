package main

import (
	"bufio"
	"context"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"os"
	"os/signal"
	"path/filepath"
	"time"

	"github.com/gofrs/flock"
	"tailscale.com/ipn"
	"tailscale.com/ipn/ipnstate"
	"tailscale.com/tsnet"
)

const version = "0.6.0"

type networkStatus struct {
	State         string `json:"state"`
	AuthURL       string `json:"auth_url,omitempty"`
	Tailnet       string `json:"tailnet,omitempty"`
	Message       string `json:"message,omitempty"`
	RoomIP        string `json:"room_ip,omitempty"`
	RoomProxyPort int    `json:"room_proxy_port,omitempty"`
	CanSwitch     bool   `json:"can_switch_network,omitempty"`
}

func main() {
	showVersion := flag.Bool("version", false, "print the helper version")
	stateDir := flag.String("state-dir", "", "directory for the Watch Party Tailscale identity")
	flag.Parse()

	if *showVersion && flag.NArg() == 0 {
		fmt.Println(version)
		return
	}
	if *stateDir == "" || flag.NArg() != 0 {
		flag.Usage()
		os.Exit(2)
	}

	// Closing the parent process's pipe also shuts down the embedded node.
	ctx, cancel := signal.NotifyContext(context.Background(), os.Interrupt)
	defer cancel()
	switchNetwork := make(chan struct{}, 1)
	go func() {
		defer cancel()
		scanner := bufio.NewScanner(os.Stdin)
		for scanner.Scan() {
			if scanner.Text() == "switch-network" {
				select {
				case switchNetwork <- struct{}{}:
				default:
				}
			}
		}
	}()

	output := json.NewEncoder(os.Stdout)
	if err := run(ctx, *stateDir, output, switchNetwork); err != nil && ctx.Err() == nil {
		_ = output.Encode(networkStatus{State: "error", Message: err.Error()})
	}
}

func run(ctx context.Context, stateDir string, output *json.Encoder, switchNetwork <-chan struct{}) error {
	if err := os.MkdirAll(stateDir, 0700); err != nil {
		return errors.New("Watch Party could not create its Tailscale setup folder.")
	}
	lock := flock.New(filepath.Join(stateDir, "node.lock"))
	locked, err := lock.TryLock()
	if err != nil {
		return errors.New("Watch Party could not open its Tailscale setup folder.")
	}
	if !locked {
		return errors.New("Tailscale is already running in another Watch Party window. Close that app and try again.")
	}
	defer lock.Close()

	server := &tsnet.Server{
		Dir:        stateDir,
		Hostname:   "watch-party",
		ControlURL: ipn.DefaultControlURL,
		// The app handles authorization URLs through the private status pipe.
		UserLogf: func(string, ...any) {},
	}
	if err := server.Start(); err != nil {
		return errors.New("Watch Party could not start its Tailscale connection.")
	}
	defer server.Close()

	bridgePort := 0
	if token := os.Getenv("WATCH_PARTY_ROOM_BRIDGE_TOKEN"); token != "" {
		port, closeBridge, err := startRoomBridge(server, os.Getenv("WATCH_PARTY_ROOM_BACKEND_PORT"), token)
		if err != nil {
			return errors.New("Watch Party could not start its private room connection.")
		}
		defer closeBridge()
		bridgePort = port
	}

	client, err := server.LocalClient()
	if err != nil {
		return errors.New("Watch Party could not read its Tailscale connection.")
	}
	ticker := time.NewTicker(time.Second)
	defer ticker.Stop()
	var previous networkStatus
	var requestedLogin bool
	connectingSince := time.Now()
	for ctx.Err() == nil {
		callCtx, cancel := context.WithTimeout(ctx, 5*time.Second)
		status, err := client.StatusWithoutPeers(callCtx)
		if err == nil && status.BackendState == ipn.NeedsLogin.String() && status.AuthURL == "" {
			// Start handles first login. Request a URL as well if a saved key expires.
			if !requestedLogin {
				err = client.StartLoginInteractive(callCtx)
				requestedLogin = true
			}
		} else {
			requestedLogin = false
		}
		cancel()
		if err != nil {
			return errors.New("Watch Party could not check Tailscale sign-in. Try connecting again.")
		}

		current := summarize(status)
		if current.State == "connected" {
			current.RoomIP = status.TailscaleIPs[0].String()
			current.RoomProxyPort = bridgePort
			current.CanSwitch = true
		}
		if current != previous {
			connectingSince = time.Now()
			if err := output.Encode(current); err != nil {
				return err
			}
			previous = current
		}
		if current.State == "connecting" && time.Since(connectingSince) > time.Minute {
			return errors.New("Tailscale did not finish connecting. Check your internet connection and try again.")
		}
		select {
		case <-ctx.Done():
		case <-ticker.C:
		case <-switchNetwork:
			if current.State != "connected" {
				continue
			}
			switchCtx, cancel := context.WithTimeout(ctx, 10*time.Second)
			err := client.SwitchToEmptyProfile(switchCtx)
			if err == nil {
				err = client.StartLoginInteractive(switchCtx)
			}
			cancel()
			if err != nil {
				return errors.New("Could not start a new Tailscale sign-in. Try again.")
			}
			requestedLogin = true
			previous = networkStatus{}
		}
	}
	return nil
}

func summarize(status *ipnstate.Status) networkStatus {
	switch status.BackendState {
	case ipn.Running.String():
		if len(status.TailscaleIPs) > 0 && status.CurrentTailnet != nil {
			return networkStatus{State: "connected", Tailnet: status.CurrentTailnet.Name}
		}
	case ipn.NeedsMachineAuth.String():
		return networkStatus{State: "waiting_for_approval"}
	case ipn.NeedsLogin.String():
		if status.AuthURL != "" {
			return networkStatus{State: "waiting_for_sign_in", AuthURL: status.AuthURL}
		}
	}
	return networkStatus{State: "connecting"}
}
