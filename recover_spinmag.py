import time
import adi
import numpy as np

DAC_ID = "serial:COM5,115200,8n1n"
DAC_NAME = "ad5791"
AMPS_PER_VOLT = 0.2
MAX_AMPS = 2.0
MIN_AMPS = -0.1
MAX_AMP_STEP = 0.05
MAX_VOLTS = MAX_AMPS / AMPS_PER_VOLT
MIN_VOLTS = MIN_AMPS / AMPS_PER_VOLT
MAX_VOLT_STEP = MAX_AMP_STEP / AMPS_PER_VOLT
STEP_PAUSE = 1.2

with adi.ad579x(uri=DAC_ID, device_name=DAC_NAME) as adi_dac:
    dac_raw = adi_dac.voltage0.raw
    dac_offset = adi_dac.voltage0.offset
    dac_scale = adi_dac.voltage0.scale
    actual_voltage = (dac_raw + dac_offset)*(dac_scale/1e3)
    actual_current = AMPS_PER_VOLT * actual_voltage

    target = 0.0
         
    if actual_current < target:
        volt_steps = np.arange(actual_voltage, target, MAX_VOLT_STEP)
    elif actual_current > target:
        volt_steps = np.arange(actual_voltage, target, -MAX_VOLT_STEP)
    else:
        print(f"Current already at requested value: {1e3*actual_current:.2f} mA.\nNo action taken")

    volt_array = np.append(volt_steps, target)
        
    print("Ramping current...")
    for val in volt_array:
        new_raw = (float(val)/(dac_scale/1e3)) - dac_offset
        adi_dac.voltage0.raw = new_raw
        time.sleep(STEP_PAUSE) # Wait betwen current steps
        dac_raw = adi_dac.voltage0.raw   # Query actual voltage
        actual_current = AMPS_PER_VOLT * (dac_raw + dac_offset)*(dac_scale/1e3)   # Convert to actual current
        print(f"\t Actual current: {(1e3*actual_current):.2f} mA...")       
        dac_raw = adi_dac.voltage0.raw   # Query actual voltage
        actual_current = AMPS_PER_VOLT * (dac_raw + dac_offset)*(dac_scale/1e3)   # Convert to actual current

    print(f"Ramp complete. Final current: {1e3*actual_current:.2f} mA\n")

    print(f"DAC Powerdown = {adi_dac.voltage0.powerdown}")
    print(f"DAC Powerdown Modee = {adi_dac.powerdown_mode}")

print("Recovery ramp complete. Check output voltages")
