# Changelog

All notable changes to this project are documented in this file.

## v2.3.7

### Added

- Firmware update details now explain that downloading uses the first 10% of the progress bar, followed by installation progress. This guidance is translated and appears on Home Assistant versions that support release-notes messages.
- Marketplace category information adding support for filtering and discovery

### Changed

- In Home Assistant 2027.1 and later, Send IR Commands only shows the Codeset field after a Device/Manufacturer is entered. Calls that specify a codeset without a manufacturer now show a clear error.

### Fixed

- Improved compatibility with newer Home Assistant versions for Remote controls, button backlights, and connection and Dock password repair dialogs.

## v2.3.6

### Added

- Connectivity filtering in the Home Assistant Marketplace

## v2.3.5

### Fixed

- Media players continue updating when the Remote reports an empty or string media duration, such as Music Assistant's TV Audio source (#191).

## v2.3.4

### Fixed

- Activity group selects now reflect the running activity when it is started outside the dropdown.

## v2.3.3

### Added

- Number, input number, and counter entities can now be selected for sharing with the Remote. Requires the Remote Home Assistant driver v0.19.0 or later.

## v2.3.2

### Fixed

- Further firmware update improvements

### Included from v2.3.0

#### Changed

- Requires Home Assistant 2026.11 or later, with improved support for renaming entities.
- Turning on an activity media player now starts its activity. Global and group players use the configured start activity, the last active media activity, or the only available media activity in their scope.

#### Fixed

- More reliable firmware downloads and installation, with clearer progress and automatic retries when starting the install.
- Failed or stalled firmware updates now stop the Home Assistant progress indicator instead of leaving it spinning.
- Connection and Dock repair notifications now stay associated with the correct Remote and clear when resolved.

## v2.3.1

### Fixed

- Further firmware update improvements

### Included from v2.3.0

#### Changed

- Requires Home Assistant 2026.11 or later, with improved support for renaming entities.
- Turning on an activity media player now starts its activity. Global and group players use the configured start activity, the last active media activity, or the only available media activity in their scope.

#### Fixed

- More reliable firmware downloads and installation, with clearer progress and automatic retries when starting the install.
- Failed or stalled firmware updates now stop the Home Assistant progress indicator instead of leaving it spinning.
- Connection and Dock repair notifications now stay associated with the correct Remote and clear when resolved.

## v2.3.0

### Changed

- Requires Home Assistant 2026.11 or later, with improved support for renaming entities.
- Turning on an activity media player now starts its activity. Global and group players use the configured start activity, the last active media activity, or the only available media activity in their scope.

### Fixed

- More reliable firmware downloads and installation, with clearer progress and automatic retries when starting the install.
- Failed or stalled firmware updates now stop the Home Assistant progress indicator instead of leaving it spinning.
- Connection and Dock repair notifications now stay associated with the correct Remote and clear when resolved.

## v2.2.0

### Added

- TV episodes shared with the Remote now show their season and episode number as a subtitle (for example, **S17E10**).
- A **Charging Type** sensor for Remotes that support wireless charging shows whether the Remote is charging on a Dock, using a wireless charger, or not charging.

### Fixed

- Improved Home Assistant 2026.9 compatibility for Remote and Dock setup, reconfiguration, and connection repairs.
- Corrected battery sensor icon states that were not rendering correctly

## v2.1.0

### Added

- An Activities option can automatically synchronize activity state changes to other configured Remotes. It is located in the option menu `Configure local settings`
- Activity states can now be synchronized across configured Remotes using the **Sync Activity States** button.
- The `update_activity` action now supports setting an activity state (`ON` or `OFF`) without running its activity sequence.

### Changed

- Expanded German, French, and Portuguese translations for configuration, Dock, WebSocket, and error-recovery flows.

### Fixed

- Restored reliable entity-configuration setup by revalidating and reconnecting the Home Assistant driver before refreshing entities.
- Manual setup of a Remote already discovered through mDNS no longer surfaces an unexpected in-progress-flow error.


## v2.0.3

### Fixed

- The `send_ir_command` action again accepts the user-visible Remote name.
- Firmware-update failures now explain when an HTTP 503 is likely caused by the Remote battery being below 50%.

## v2.0.2

### Fixed

- Integration now requires `unfurled` 0.4.0, which provides the required Remote entity API.
- Media-player artwork larger than 5 MB is now downloaded and resized instead of being rejected.

## v2.0.1

### Added

- Optional resizing of media-player artwork before it is sent to the Remote.
- Optional automatic configuration of newly shared Home Assistant entities.

### Changed

- Battery icons now reflect charge level and charging method.
- Media-player controls follow the active activity and advertise only supported volume and mute controls.

### Fixed

- Media-player refreshes no longer create an unhandled error when the Remote disconnects.
