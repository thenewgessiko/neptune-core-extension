# Neptune Core

One music extension for Neptune, combining the Combine engine with Spotify metadata and Deezer, YouTube Music, SoundCloud and Neptune audio providers.

## Default provider order

- Metadata: Spotify
- Audio: Deezer → YouTube Music → SoundCloud → Neptune
- Priority Mode: disabled by default; the provider order is configurable.

Neptune Core includes independent provider sign-in, fallback, RSS podcasts and a unified diagnostic report with copy and export. Tidal is not included.

## Branches

- `main` contains stable releases only.
- `dev` hosts integration work and experimental builds.

Stable releases are published manually by TheNewGessiko via [GitHub Releases](https://github.com/thenewgessiko/neptune-core-extension/releases).
