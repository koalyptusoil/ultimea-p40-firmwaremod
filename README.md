# ultimea-p40-firmwaremod

Modded firmware for the Ultimea Apollo P40 to reduce input lag and fix the colour banding that occurs when digital keystone correction is enabled, along with a bunch of other questionable decisions made in the stock firmware.

## Why?

The firmware this thing shipped with is genuinely awful, and none of the official firmware updates ever addressed its fundamental issues. The hardware itself is actually pretty decent for what it costs.

- **Ships with a debug build of Android and unauthenticated root ADB permanently enabled over Wi-Fi.** Who in their right mind thought this was a good idea?
- **Throws away 99.6% of its representable colours when keystone is enabled.** The keystone renderer uses RGB565 instead of ARGB8888, going from 16.7 million possible colours to 65,536. This is why gradients look like absolute garbage with keystone enabled.
- **An unnecessarily inefficient keystone implementation.** Instead of processing the most recent frame, the keystone daemon maintains multiple oversized frame queues, seemingly as a cheap way of keeping the implementation stable at the expense of input lag.
- **Approximately six frames of completely avoidable latency.** Between the keystone buffers, motion smoothing, temporal noise reduction and the hardware scaler not operating in its low-latency mode, it's no wonder gaming on this thing feels awful.
- **Pretends to be a 4K HDR projector through its HDMI EDID**, despite being a native 1080p projector that has no business attempting HDR tone mapping.
- An absurd amount of leftover factory debugging code, logging and background services running for seemingly no good reason.

## What was changed?

### Input lag

- Patched `xcker.ko` to automatically enable the hardware scaler's Game Mode and No-Delay Mode for progressive 60 Hz HDMI inputs.
- Reduced the keystone output buffer queue from 6 buffers to 2.
- Replaced the 4-frame capture backlog with a latest-frame-wins approach. There's no point rendering old frames when a newer one is already available.
- Removed redundant synchronous Android property calls and debug logging that were happening on every single frame.
- Disabled MEMC (motion smoothing) and temporal noise reduction for HDMI.

### Image quality

- Changed the keystone renderer from RGB565 to ARGB8888, restoring full 24-bit colour while retaining 4× MSAA for the edges.
- Replaced the misleading factory EDIDs with native 1080p60 SDR EDIDs.
- Eliminated unnecessary 4K downscaling and HDR tone mapping by having source devices output the resolution the projector actually supports.

### General cleanup

- Locked down unauthenticated network ADB.
- Disabled unnecessary factory debugging and excessive system logging.
- Disabled the cheesy boot video.
- Disabled unnecessary background services, including Miracast, CAS, AI-EQ and swap.
- Disabled the background automatic keystone and autofocus loops while retaining manual keystone adjustment and the camera autofocus HAL.
- Enabled low-latency video decoding.

## Results

| | Stock firmware | Modded firmware |
|---|---|---|
| Measured input lag | ~150 ms | ~50 ms |
| Keystone colour depth | 16-bit | 24-bit |
| HDMI EDID | 4K HDR | 1080p60 SDR |
| Motion smoothing | Enabled | Disabled (bye soap opera effect) |
| Temporal noise reduction (HDMI) | Enabled | Disabled |
| Unauthenticated network root ADB | Enabled | Locked down |

Input lag went from approximately 150 ms to 50 ms on my unit with digital keystone enabled. That's a reduction of roughly 67%, or six frames at 60 Hz.

## Caveats

- No more Miracast. Not that I'd particularly recommend connecting a device running an Android build this old to your network anyway.
- Automatic keystone and background autofocus adjustments are disabled.
- The projector now advertises itself as a 1080p60 SDR display. No more pretending it's something it isn't.
- Some of the built-in audio processing features have been disabled.
- This is still based on the stock Android firmware. It is by no means a fully hardened or up-to-date Android installation.

## How to flash

Now that you've presumably read through the caveats and accepted responsibility for potentially turning your projector into a rather large paperweight, here's how to flash it.

I've tested this firmware on my own unit, but that doesn't necessarily mean it'll work on every hardware revision of the P40. 

**Flash at your own risk.** Make sure you have a copy of the correct stock firmware for your unit before proceeding.

1. Get a USB flash drive (8 GB or larger) and format it as FAT32 using an MBR partition table.
2. Download the modded firmware and rename it to `MstarUpgrade9255BGA.bin`.
3. Copy the file to the root of the flash drive.
4. With the projector already powered on, plug in the flash drive. It should automatically detect the firmware image and initiate the update process.
5. **Do not unplug the flash drive or turn off the projector while the firmware is being flashed.**
6. Once the update has completed and the projector has booted back up, remove the flash drive.

For more information, refer to [Ultimea's official Apollo P40 firmware update guide](https://support.ultimea.com/hc/en-us/articles/25992009906329-How-to-upgrade-the-Apollo-P40-software-to-V3-19).
