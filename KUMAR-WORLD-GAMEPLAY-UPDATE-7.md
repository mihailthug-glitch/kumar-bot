# Kumar World — Gameplay Update 7

## Shared home room presence (WebSocket)

- Added authenticated room membership to `kumar_world_realtime.Hub`.
- `room_enter` is authorized server-side on every entry using `KWH.visit_home`, so home ownership, building availability and privacy/friends rules are checked again rather than trusted from the client.
- Multiple connected users can join the same owner's home instance. The hub sends `room_state`, `room_join`, `room_pos`, `room_me`, and `room_leave` messages.
- Added bounded room coordinates and server-side movement speed limiting. Clients cannot teleport by submitting arbitrary room coordinates.
- Membership is cleaned up on explicit leave, disconnect, failed sends, and reconnect.
- The Mini App displays other occupants and exposes directional controls for moving inside the room. Movement is synchronized through the existing authenticated WebSocket.
- If the WebSocket reconnects while a home is open, the client requests room entry again and the server revalidates access.

## Security and scope

- The owner UID in a client message is only a room selector; it is not proof of access. The server independently checks `KWH.visit_home` against current global data and evolution state.
- Room movement is ephemeral; this update does not persist visitor coordinates across sessions.
- This implements shared presence and synchronized movement in home interiors. It does not yet add collision geometry inside rooms, drag-and-drop furniture, or interiors for every public building.

## Tests

- Added protocol tests for shared membership, privacy denial, bounded movement, disconnect cleanup, and reconnect cleanup.
