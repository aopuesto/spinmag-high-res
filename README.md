# Control Scripts for high-resolution control of SpinMag system using Kepco BOP
Manual control of the Kepco power supply is too coarse to bring an NV- diamond spin defects reliably onto resonance with a dielectric resonator. Therefore, we control the Kepco output with the 20-bit Digital-to-Analog converter (DAC) on an Analog Devices Inc (ADI) EVAL-AD5791ARDZ board.


## Software Setup
The requirements.txt contains the necessary Python packages. Recommended to use pip to install.
DO NOT UPGRADE pylibiio beyond version 0.25, as this will completely break the iio implementation.

Besides the python packages you will also need to download the ADI libiio drivers from
https://github.com/analogdevicesinc/libiio/releases#release-v0.25
For Windows, find and download the v0.25 setup wizard: libiio-0.25.gb6028fd-setup.exe under 'Assets'


## Hardware Setup
1) Keep the DAC board powered with an additional DC jack. Do not simply rely on the laptop-USB connection, in case of unintended laptop shutdown or disconnection. If the DAC output jumps from high voltage to zero, the back emf from the coils could damage the Kepco power supply.
2) Recommended to connect output cables to VOUT_BUFF, not VOUT to ensure full output range.
3) Ensure the board's powerdown_mode attribute is set to "6kohm_to_gnd" to make sure VOUT_BUFF is locked to 0.0V when powerdown=1  
4) Check the output polarity of the VOUT_BUFF cables before connecting to the Kepco: consistently running the coils at a high field antiparallel to the permanent magnet field will de-magnetize the poles.


## spinmag_control
This is the main control script.
Instructions TBC


## recover_spinmag
In the event that spinmag_control.py crashes with an unhandled error, the DAC board will NOT automatically power down - it will maintain whatever the voltage was at the time of the crash.

**DO NOT** simply re-run the spinmag_control script if the program terminated with high voltage output.
Instead, run this recovery script to safely ramp the DAC board back to zero before running spinmag_control  again.

In future versions, the spinmag_control script will initialise with safe start-up, detecting the state of output voltage, slowly ramping it down to zero before letting the user take control.  
