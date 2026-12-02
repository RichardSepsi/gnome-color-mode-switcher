# gnome-color-mode-switcher
A python script for changing a monitor's color mode with a GUI. 
Wide gamut screens will show oversaturated colors by default, as everything using sRGB will have its colors stretched to the current gamut set through the monitor's color profile (The monitor receives color values from 0-255, but color space info is not included). This can be solved by turning on **sdr-native** which correctly maps the RGB value output based on the color space that is supposed to be shown (So a monitor set to DCI-P3 mode will receive an accurately translated signal, meaning if a monitor is supposed to show a certain sRGB color, instead of feeding the values directly to the monitor, the values will first be converted to the respective DCI-P3 equivalent). This way all colors can be accurately shown at the same time, without needing to restrict the monitor's color gamut in the OSD. The reason why this script exists is bacause there is no way to change this easily in the GUI yet, so for each monitor configuration, you'd have to write the commands to change the respective color modes, with this script it can be done easily.

Limitations:
1. For each monitor setup, reconfiguration will be necessary. (For example: if you unplug one of the monitors, or you plug the monitor into a different port etc.)
2. Fullscreen apps and games typically skip the step of combining all content on the screen before sending the final signal to the monitor, saving GPU power and reducing delay. With sdr-native active, this step cannot be skipped. The only solution is to temporarily revert to default mode if the performance/delay hit is big enough.
3. Only Wayland native apps that use the Wayland color management can display wide gamut colors. X11 apps are capped to sRGB all the time.


## Usage

### Dependencies

1. Gnome 50+ (Gnome 48 and 49 do not support sdr-native. The script should still work, but the main reason to use it disappears.)
2. python3-gobject (The package is also called python3-gi on some distros)


### Running and using the script
Running for the first time:
Open the folder containing the script in nautilus, right click and pick "Open in Console".
Then type:
```python3 color-mode-switcher.py```

After that a GTK4 window will appear. All of your connected monitors should be there. For monitors that support wide color gamuts, change the mode to "Wide gamut, sRGB shown correctly (sdr-native)" via the dropdown.

Switching it on for monitors that only support the sRGB color space is pointless. Some screens may not even offer the option at all, if wide-gamut capabilities are not reported in its EDID data. Screens that support HDR will also show that as an option, but choosing it is the same thing as enabling HDR in the Gnome settings. 

If "Keep after restart" is checked, Gnome will then remember the new color mode configuration for that specific monitor setup (If you pick Keep changes). Unchecking it will only switch it temporarily.

Click "Apply" to apply the new configuration.

"Restore saved choices" should reapply settings you have chosen for each monitor matched by model and serial number if the monitor setup changes. It didn't work very well when I tested it, your mileage may vary.

The "Refresh" button resets the dropdowns to what is currently set for each monitor.
"Add to app menu" should create a menu entry for the script, so you won't have to run it through the command line. I haven't tested this yet.

## AI use disclosure

The entire script was written by Claude Sonnet 5.5 based on my instructions. AI was also used to check grammar errors/typos in the README, which was otherwise written by me.
