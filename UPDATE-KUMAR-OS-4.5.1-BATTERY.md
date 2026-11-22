# Kumar OS 4.5.1 — Battery fixes

- Fixed `v4_charge_full`: the API response now imports and returns `battery_cap`, preventing a NameError after charging.
- Removed duplicate app-launch battery charges for Terminal, Kumar Defender, and Exploit Lab. Their actual operations continue to charge their documented battery costs.
- Added regression tests for exact battery spending, charging to 200% with the second battery, and avoiding duplicate launch costs.

Install by replacing the project files with this archive. Python cache folders and `.pyc` files are intentionally excluded.
