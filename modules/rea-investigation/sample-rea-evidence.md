# Scope
- Target: Lantern Notes 2.3.1, a made-up note-taking program; test build supplied by its maker.
- Mode: offline and read only. Nothing is run and nothing is contacted for this investigation.

# Restricted
- qa-heron
- Project Marigold

# Evidence

## static: app manifest
- The manifest declares the permission "network.send".
- The manifest lists one remote host: sync.lantern-notes.example.
- The manifest names the build "Project Marigold nightly 2.3.1".

## static: unpacked script sync.js
- A function named uploadNote builds a request body from the fields title and text.
- The setting "sync.enabled" is read before uploadNote is called.

## runtime: recorded session 1, sync switched on, tester qa-heron
- 10:02:11 POST https://sync.lantern-notes.example/v1/notes returned 200; the request body held the note text "milk, eggs".
- 10:02:11 the request carried an Authorization header; its value was not recorded.
- 10:05:40 the note was edited and a second POST to the same address returned 200.

## runtime: recorded session 2, sync switched off
- In 15 minutes of use, with 4 notes written, no request left the device.
