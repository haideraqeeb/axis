import { useEffect, useState } from 'react'
import camera from './assets/camera.jpg'
import cinema from './assets/cinema.webp'
import mountains from './assets/mountains.jpg'
import nightRoad from './assets/night-road.jpg'
import type { PlayerTarget } from './playback'
import { currentRoom, roomSources, type HostedRoom } from './rooms'

const sourceArt = {
  video: { image: camera, description: 'Stream an MP4 or sync two copies.' },
  magnet: { image: nightRoad, description: 'Paste a magnet link to start a stream.' },
  torrent: { image: mountains, description: 'Choose an MP4 from a .torrent file.' },
}

export function HomeScreen({ player, onOpenPlayer }: {
  player: PlayerTarget | null
  onOpenPlayer: (target: PlayerTarget) => void
}) {
  const [room, setRoom] = useState<HostedRoom | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    void currentRoom(controller.signal).then((next) => {
      if (!controller.signal.aborted) setRoom(next)
    }).catch(() => {
      // Source and invite links remain available when room status is unavailable.
    })
    return () => controller.abort()
  }, [])

  return (
    <>
      <section className="hero" aria-labelledby="home-title">
        <img className="hero-art" src={cinema} alt="" fetchPriority="high" />
        <div className="hero-content">
          <h1 id="home-title">Movie night.<br /><span>In sync.</span></h1>
          <p>Bring a video, invite one person, and watch together from anywhere.</p>
          <div className="hero-actions">
            <a className="button" href="#host"><span className="play-glyph" aria-hidden="true" /> Host a room</a>
            <a className="button secondary" href="#join">Join a room <span aria-hidden="true">→</span></a>
          </div>
        </div>
      </section>

      <div className="browse">
        {(room || player?.role === 'guest') && (
          <section className="room-shelf" aria-labelledby="resume-title">
            <h2 id="resume-title">Back to your room</h2>
            {room && (
              <div className="resume-room">
                <div>
                  <h3 className="room-title">{room.source.title}</h3>
                  <span className="status" data-state={room.guest_joined ? 'ready' : 'checking'}>
                    {room.guest_joined ? 'Guest seat reserved' : 'Waiting for a guest'}
                  </span>
                </div>
                <div className="resume-actions">
                  {Boolean(room.source.local_video || room.torrent_session) && (
                    <button type="button" onClick={() => onOpenPlayer({ role: 'host', roomId: room.id })}>
                      <span className="play-glyph" aria-hidden="true" /> Open player
                    </button>
                  )}
                  <a className="button secondary" href="#host">Manage room</a>
                </div>
              </div>
            )}
            {player?.role === 'guest' && (
              <div className="resume-room">
                <h3>Joined room</h3>
                <a className="button" href="#player"><span className="play-glyph" aria-hidden="true" /> Resume player</a>
              </div>
            )}
          </section>
        )}

        <section aria-labelledby="sources-title">
          <h2 id="sources-title">Choose a source</h2>
          <ul className="source-shelf">
            {roomSources.map(({ id, label }) => (
              <li key={id}>
                <a className="source-card" href={`#host/${id}`}>
                  <img src={sourceArt[id].image} alt="" width="960" height="540" />
                  <div className="source-card-copy">
                    <h3>{label}</h3>
                    <p>{sourceArt[id].description}</p>
                  </div>
                  <span className="card-arrow" aria-hidden="true">↗</span>
                </a>
              </li>
            ))}
          </ul>
        </section>
      </div>
    </>
  )
}
