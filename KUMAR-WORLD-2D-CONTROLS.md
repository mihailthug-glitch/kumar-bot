# Kumar World — 2D controls pass

- Camera and map artwork use a strict top-down 2D layout. Building footprints are flat; pseudo-height side walls were removed.
- The virtual joystick remains enabled and is anchored inside `#city-map`, at its lower-left corner.
- The map viewport establishes its own positioning and stacking context. The canvas is explicitly placed behind the HUD, joystick, and contextual interaction control.
- The joystick uses pointer capture, a centered spring knob, and sends normalized movement input; it is not rendered in a separate row below the game.
- No separate bottom row of gameplay controls was added. Context actions remain inside the game viewport.

Validation: `node --check kumar_city_map.js`; `node test_kumar_app_realtime.js`; `node test_kumar_app_public_interiors.js`; targeted Python tests for world update/interiors/presence.
