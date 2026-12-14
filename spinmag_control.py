import time
import adi

import numpy as np
import pyvisa as pv


######## CONFIGURATIONS ########
# ID configurations for devices. COM ports and USB ports may need changing.
DAC_ID = "serial:COM5,115200,8n1n"
ID_POWERMETER = "USB0::0x1313::0x8075::P5003523::INSTR"


# Setup for control of Kepco via ADI EVAL-5791ARDZ
SAFE_MODE = True
DAC_NAME = "ad5791"
DAC_MODE = "offset_binary"
DAC_IDLE_MODE = "6kohm_to_gnd"  # Important! Keeps DAC output at zero when "powerdown"=1.
MAX_AMPS = 2.0
MIN_AMPS = -0.1
MAX_AMP_STEP = 0.10         # Hard-code current ramp rate (per second)
STEP_PAUSE = 1.2            # Settle pause between ramp steps in seconds
SCAN_PAUSE = 0.25           # Moderate settle pause for medium-speed scans
SWEEP_PAUSE = 0.1           # Faster settle pause for quick sweeps around a centre

# ATTENTION: Kepco BOP current output is controlled by DAC voltage output
# Current (+/- 2.0 amps) is controlled with analogue voltage input of +/-10.0 volts
# Below are the conversions from power supply limits (amps) to DAC output limits (volts)
AMPS_PER_VOLT = 0.2 # If +2.0 amp output (max) is desired, +10.0 volts must be supplied
MAX_VOLTS = MAX_AMPS / AMPS_PER_VOLT
MIN_VOLTS = MIN_AMPS / AMPS_PER_VOLT
MAX_VOLT_STEP = MAX_AMP_STEP / AMPS_PER_VOLT

# Thorlabs Powermeter setup
LASER_WAVELENGTH_NM = 525
PICK_OFF_FRACTION = 0.1
READ_TERM_POWERMETER = '\n'
WRITE_TERM_POWERMETER = '\n'
TIMEOUT_POWERMETER = 5_000    # milliseconds; choose 5–10 s for robustness


CMD_LIST = ["off",                  # Safe shutdown
            "help",                 # List commands
            "mA", "b+", "b-",       # Power supply control (1)
            "scan", "sweep",        #                      (2)
            "laser",                # Powermeter read
            ]

######## HELPER FUNCTIONS ########

def configure_ADI_DAC(adi_dac):
    print("Configuring DAC control of Kepco Power Supply...")
    adi_dac.voltage0.powerdown = 1
    adi_dac.powerdown_mode = DAC_IDLE_MODE
    adi_dac._ctrl.attrs["coding_select"].value=DAC_MODE  #Correct conversion between bits and volts
    dac_raw = adi_dac.voltage0.raw
    dac_offset = adi_dac.voltage0.offset
    dac_scale = adi_dac.voltage0.scale
    dac_powerdown = adi_dac.voltage0.powerdown
    dac_powerdown_mode = adi_dac.powerdown_mode
    print(f"DAC startup params:\n\t raw = {dac_raw}\n\t offset = {dac_offset}\n\t dac_scale = {dac_scale}")
    dac_vout = (dac_raw + dac_offset)*(dac_scale/1e3)
    print(f"Initial DAC settings: {dac_vout} V")
    print(f"Attempting to set initial output to 0 V...") 
    adi_dac.voltage0.raw = -1*dac_offset
    dac_raw = adi_dac.voltage0.raw
    dac_vout = (dac_raw + dac_offset)*(dac_scale/1e3)
    print(f"\traw: {dac_raw}")
    print(f"\toffset: {dac_offset}")
    print(f"\tscale: {dac_scale}")
    print(f"\tpowerdown_mode: {dac_powerdown_mode}")         
    print(f"\tpowerdown: {dac_powerdown}")        
    print(f"Confingured DAC output: {dac_vout} V")

    if not (dac_vout < MAX_VOLT_STEP):
        raise RuntimeError("Configured DAC output not close to 0V.\nInspect/change startup behaviour of DAC board.")
        
    print("ADI DAC board configured for control of KEPCO BOP. You may now connect power")
    dac_connected = False
    while not dac_connected:
        if SAFE_MODE:
            dac_connected = input("Ready for voltage output? DAC outputs to the Kepco? 'Yes' to continue: ")
        else:
            dac_connected = "Yes"
        if dac_connected=="Yes":
            adi_dac.voltage0.powerdown = 0
            print("DAC powered up (powerdown = 0). Kepco now under DAC control.")
            print("\nDO NOT SUDDENLY DISCONNECT OR TURN OFF DAC.\n")
            break
    
    return (adi_dac.voltage0.raw, adi_dac.voltage0.offset, adi_dac.voltage0.scale)



def configure_powermeter(powermeter, wavelength_nm=525):
    print("Configuring Thorlabs PowerMeter...")
    powermeter.timeout = TIMEOUT_POWERMETER
    powermeter.write_termination = WRITE_TERM_POWERMETER
    powermeter.read_termination = READ_TERM_POWERMETER
    print("Instrument:", powermeter.query("*IDN?").strip())
    print("Initial error state:", powermeter.query("SYST:ERR?").strip())
    powermeter.write("*CLS")
    powermeter.write(":CONF:POW")
    powermeter.write("SENS:POW:RANG:AUTO ON")
    #wav_nm = float(powermeter.query(":SENS:CORR:WAV?"))
    powermeter.write(f":SENS:CORR:WAV {wavelength_nm}")
    _ = input(f"Powermeter configured for pick-off fraction of {PICK_OFF_FRACTION} at {LASER_WAVELENGTH_NM} nm. Press Enter to confirm.")
    return None


def set_ADI_current(adi_dac, target_current, report=True):
    # Acquire actual current value
    dac_raw = adi_dac.voltage0.raw
    dac_offset = adi_dac.voltage0.offset
    dac_scale = adi_dac.voltage0.scale
    actual_voltage = (dac_raw + dac_offset)*(dac_scale/1e3)
                
    actual_current = AMPS_PER_VOLT * actual_voltage

    # Check for bad values
    if not isinstance(target_current, float):
        print("Requested value not a float. Command ignored")
    elif target_current > MAX_AMPS:
        print("Requested current above max limit. Command ignored")
    elif target_current < MIN_AMPS:
        print("Requested current below min limit. Command ignored")
    else:
        # Safely ramp current
        target_voltage = target_current / AMPS_PER_VOLT
        if np.abs(target_voltage - actual_voltage) <= MAX_VOLT_STEP:
            volt_array = [target_voltage]
        else:
            if actual_current < target_current:
                volt_steps = np.arange(actual_voltage, target_voltage, MAX_VOLT_STEP)
            elif actual_current > target_current:
                volt_steps = np.arange(actual_voltage, target_voltage, -MAX_VOLT_STEP)
            else:
                print(f"Current already at requested value: {1e3*actual_current:.2f} mA.\nNo action taken")
                return actual_current   # Early return if current is already at requested value
            volt_array = np.append(volt_steps, target_voltage)
        
        print("Ramping current...")
        for val in volt_array:
            new_raw = (float(val)/(dac_scale/1e3)) - dac_offset
            adi_dac.voltage0.raw = new_raw
            time.sleep(STEP_PAUSE) # Wait betwen current steps
            dac_raw = adi_dac.voltage0.raw   # Query actual voltage
            actual_current = AMPS_PER_VOLT * (dac_raw + dac_offset)*(dac_scale/1e3)   # Convert to actual current
            print(f"\t Actual current: {(1e3*actual_current):.2f} mA...")       

        # Request current, extract true value 
        dac_raw = adi_dac.voltage0.raw   # Query actual voltage
        actual_current = AMPS_PER_VOLT * (dac_raw + dac_offset)*(dac_scale/1e3)   # Convert to actual current
        if report:
            print(f"Ramp complete. Final current: {1e3*actual_current:.2f} mA\n")

    return actual_current


def field_scan(adi_dac, amp_end, bit_step, report=True):
    #TODO change "bit_step" variable to a voltage
    # Acquire current
    dac_raw = adi_dac.voltage0.raw
    dac_offset = adi_dac.voltage0.offset
    dac_scale = adi_dac.voltage0.scale
    actual_voltage = (dac_raw + dac_offset)*(dac_scale/1e3)
    actual_current = actual_voltage*AMPS_PER_VOLT
    if bit_step > 100:
        print(f"Bit step too large. Use 'mA' command")
    elif amp_end >= MAX_AMPS:
        print(f"Final current value too large. Must be below {MAX_AMPS} A")
    elif amp_end <= MIN_AMPS:
        print(f"Final current value too small. Must be above {MIN_AMPS} A")
    else:
        volt_step = bit_step*(dac_scale/1e3)
        volt_end = amp_end / AMPS_PER_VOLT
        if actual_current < amp_end:
            scan_steps = np.arange(actual_voltage, volt_end, volt_step)
        elif actual_current > amp_end:
            scan_steps = np.arange(actual_voltage, volt_end, -volt_step)
        else:
            print(f"Empty scan. No action taken")
            return actual_current

        # Scan field
        scan = np.append(scan_steps, volt_end)
        print(f"Stepping current in steps of {1e3*AMPS_PER_VOLT*volt_step:.3f} mA")
        try:
            for val in scan:
                new_raw = (float(val)/(dac_scale/1e3)) - dac_offset
                adi_dac.voltage0.raw = new_raw
                time.sleep(SCAN_PAUSE) # Wait betwen current steps
                dac_raw = adi_dac.voltage0.raw   # Query actual voltage
                actual_current = AMPS_PER_VOLT * (dac_raw + dac_offset)*(dac_scale/1e3)   # Convert to actual current
                print(f"\t Actual current: {(1e3*actual_current):.3f} mA...")
        except KeyboardInterrupt as ki_scan:
            print(f"--->>> Scan Stopped!!! Actual current: {(1e3*actual_current):.3f} mA <<<---")
        finally:
            # Request current, extract true value 
            dac_raw = adi_dac.voltage0.raw   # Query actual voltage
            actual_current = AMPS_PER_VOLT * (dac_raw + dac_offset)*(dac_scale/1e3)   # Convert to actual current
            if report:
                print(f"Scan complete. Final current: {1e3*actual_current:.3f} mA\n")   
    return actual_current


def field_sweep(adi_dac, amp_fullwidth, steps, report=True):
    ''' Continually sweep across a current magnetic field values'''
    # Acquire current
    dac_raw = adi_dac.voltage0.raw
    dac_offset = adi_dac.voltage0.offset
    dac_scale = adi_dac.voltage0.scale
    actual_voltage = (dac_raw + dac_offset)*(dac_scale/1e3)
    actual_current = actual_voltage*AMPS_PER_VOLT
    amp_max = actual_current + (amp_fullwidth/2)
    amp_min = actual_current - (amp_fullwidth/2)
    amp_step = amp_width/steps
    if amp_step >= MAX_AMP_STEP*(SWEEP_PAUSE/STEP_PAUSE):
        print(f"Current steps too large to sweep. Sweep across smaller range or with more steps.")
    else:
        volt_step = amp_step/AMPS_PER_VOLT
        volt_max = amp_max/AMPS_PER_VOLT
        volt_min = amp_min/AMPS_PER_VOLT
        raw_max = (float(volt_max)/(dac_scale/1e3)) - dac_offset
        raw_min = (float(volt_min)/(dac_scale/1e3)) - dac_offset

        # Continually sweep voltages until Keyboard Interrupt
        direction = 1  # Start by sweeping upwards
        try:
            print(f"\nSweeping current between {1e3*(amp_max):.2f} mA and {1e3*(amp_min):.2f} mA....")
            print(f"One sweep cycle should take {2*steps*SWEEP_PAUSE:.1f} s")
            while True:
                time.sleep(SWEEP_PAUSE)
                if direction == 1:
                    raw_temp = dac_raw + volt_step/(dac_scale/1e3)
                    dac_raw = min(raw_temp, raw_max)
                    adi_dac.voltage0.raw = dac_raw
                    if dac_raw >= raw_max:
                        direction = -1
                else:
                    raw_temp = dac_raw - volt_step/(dac_scale/1e3)
                    dac_raw = max(raw_temp, raw_min)
                    adi_dac.voltage0.raw = dac_raw
                    if dac_raw <= raw_min:
                        direction = 1
        except KeyboardInterrupt as ki_sweep:
            print("\nSweep stopped.")
        finally:
            # Request current, extract true value 
            dac_raw = adi_dac.voltage0.raw   # Query actual voltage
            actual_current = AMPS_PER_VOLT * (dac_raw + dac_offset)*(dac_scale/1e3)   # Convert to actual current
            if report:
                print(f"Sweep complete. Final current: {1e3*actual_current:.3f} mA\n") 
    return actual_current   

    
def read_power(powermeter, report=True):
    print("Reading laser power...")
    pick_off_power = float(powermeter.query(":READ?"))
    power = pick_off_power * (1.0/PICK_OFF_FRACTION - 1.0)
    if report:
        print(f"Laser power: {power:.3E} W")
    return power


def magnet_shutdown(adi_dac):
    print("Ramping down to power off...")
    set_ADI_current(adi_dac, 0.0)
    adi_dac.powerdown_mode = DAC_IDLE_MODE
    adi_dac.voltage0.powerdown = 1
    print("Magnet ramp down complete")



if __name__== "__main__":    
    ''' Main control loop '''
    #### Context manager for hardware connections ####
    rm = pv.ResourceManager()
    cxns = rm.list_resources()
    # Check powermeter connection
    if not (ID_POWERMETER in cxns):
        raise RuntimeError("Cannot access Powermeter. Check power, connection and address")
    # Don't connect DAC until 0.0V output is established
    if SAFE_MODE:
        dac_ready=False
        while not dac_ready:
            dac_check = input("Are DAC cables disconnected from Kepco? 'Yes' to continue: ")
            if dac_check=="Yes":
                dac_ready = True
    
    # Initialise variables as "None"
    true_current_mA = None
    laser_power_mW = None
    
    # try-finally block must sit within context manager to ensure "finally" block runs before disconnections
    with (adi.ad579x(uri=DAC_ID, device_name=DAC_NAME) as adi_dac,
          rm.open_resource(ID_POWERMETER) as powermeter):
        try:  
            dac_raw, dac_offset, dac_scale = configure_ADI_DAC(adi_dac)
            print(f"Configured {DAC_NAME}")
            configure_powermeter(powermeter, wavelength_nm=LASER_WAVELENGTH_NM)
            print(f"Powermeter ({ID_POWERMETER}) configured.\n\n")

            #### MAIN CONTROL LOOP ####
            while True:
                current_specs = (f"\tcurrent (mA): {true_current_mA:{".2f" if true_current_mA is not None else ""}}\n"
                                + f"\tlaser (mW): {laser_power_mW:{".0f" if laser_power_mW is not None else ""}}\n"
                                )
                prompt = ("\n------------------------\nCURRENT DATA:\n"
                        + f"{current_specs}\n"
                        + "\n>>>>AWAITING USER COMMAND... ")
                input_list = input(prompt).split()

                if len(input_list)==0:
                    continue
                else:
                    command = input_list[0]

                if command not in CMD_LIST:
                    print("Command not in command list. Try again")
                    continue
                
                if command == "off":
                    # Break out of while loop, jump to "finally" block
                    break
                
                elif command == "help":
                    print("Available commands::\n")
                    print(CMD_LIST)
                            

                elif command == "mA":
                    if len(input_list) == 1:
                        dac_raw = adi_dac.voltage0.raw
                        dac_scale = adi_dac.voltage0.scale
                        dac_offset = adi_dac.voltage0.offset
                        actual_voltage = (dac_raw + dac_offset)*(dac_scale/1e3)
                        true_current_mA = 1e3*AMPS_PER_VOLT*actual_voltage
                        print(f"Actual current: {true_current_mA:.2f} mA")
                    elif len(input_list) ==2:
                        try:
                            amps = float(input_list[1])/1e3
                        except:
                            print("Requested mA must be convertible to float")
                            continue
                        true_current_mA = 1e3*set_ADI_current(adi_dac, amps)
                    else:
                        print("ERROR! Too many arguments") 


                elif command == "b+":
                    if true_current_mA is None:
                        print("Use 'mA' command to set a current first")
                        continue
                    
                    # Check if b+ is likely to cause overflow 
                    old_dac_raw = adi_dac.voltage0.raw
                    dac_offset = adi_dac.voltage0.offset
                    dac_scale = adi_dac.voltage0.scale
                    actual_voltage = (old_dac_raw + dac_offset)*(dac_scale/1e3)
                    
                    if actual_voltage >= 0.98*(MAX_AMPS/AMPS_PER_VOLT):
                        print("Output voltage too close to maximum. Command ignored to prevent DAC overflow")
                        continue 
                    if len(input_list) == 1:
                        old_dac_raw = adi_dac.voltage0.raw
                        dac_raw = old_dac_raw + 1
                        adi_dac.voltage0.raw = dac_raw
                        dac_offset =adi_dac.voltage0.offset
                        dac_scale =adi_dac.voltage0.scale
                    else:
                        try:
                            k = int(input_list[1])
                        except:
                            print("k should be convertable to int")
                            continue
                        dac_scale = adi_dac.voltage0.scale
                        volt_step = k*(dac_scale/1e3)
                        if volt_step > MAX_VOLT_STEP:
                            print("Request number of bit jumps too large. Use 'mA' command instead")
                        else:
                            old_dac_raw = adi_dac.voltage0.raw
                            dac_raw = old_dac_raw + k
                            adi_dac.voltage0.raw = dac_raw
                            dac_offset =adi_dac.voltage0.offset
                            dac_scale =adi_dac.voltage0.scale
                    actual_voltage = (dac_raw + dac_offset)*(dac_scale/1e3)
                    true_current_mA = 1e3*AMPS_PER_VOLT*actual_voltage
                    print(f"New current: {true_current_mA:.2f} mA")
                    

                elif command == "b-":
                    if true_current_mA is None:
                        print("Use 'mA' command to set a current first")
                        continue

                    # Check if b- is likely to cause underflow 
                    old_dac_raw = adi_dac.voltage0.raw
                    dac_offset = adi_dac.voltage0.offset
                    dac_scale = adi_dac.voltage0.scale
                    actual_voltage = (old_dac_raw + dac_offset)*(dac_scale/1e3)
                    
                    if actual_voltage <= -0.98*(MAX_AMPS/AMPS_PER_VOLT):
                        print("Output voltage too close to minimum. Command ignored to prevent DAC underflow")
                        continue 

                    if len(input_list) == 1:
                        old_dac_raw = adi_dac.voltage0.raw
                        dac_raw = old_dac_raw - 1
                        adi_dac.voltage0.raw = dac_raw
                        dac_offset =adi_dac.voltage0.offset
                        dac_scale =adi_dac.voltage0.scale
                    else:
                        try:
                            k = int(input_list[1])
                        except:
                            print("k must be convertible to int")
                            continue
                        dac_scale = adi_dac.voltage0.scale
                        volt_step = k*(dac_scale/1e3)
                        if volt_step > MAX_VOLT_STEP:
                            print("Request number of bit jumps too large. Use 'mA' command instead")
                        else:
                            old_dac_raw = adi_dac.voltage0.raw
                            dac_raw = old_dac_raw - k
                            adi_dac.voltage0.raw = dac_raw
                            dac_offset =adi_dac.voltage0.offset
                            dac_scale =adi_dac.voltage0.scale
                    actual_voltage = (dac_raw + dac_offset)*(dac_scale/1e3)
                    true_current_mA = 1e3*AMPS_PER_VOLT*actual_voltage
                    print(f"New current: {true_current_mA:.2f} mA")


                elif command=="scan":
                    if len(input_list) != 3:
                        print("\tCommand needs 2 inputs:\n1) target current (mA)\n2) scan step (bits)")
                    else:
                        try:
                            target_amps = float(input_list[1])/1e3 # convert from mA
                            bit_step = int(input_list[2])
                        except:
                            print("milliamps/bit_step must be convertible to float/int")
                            continue
                        true_current_mA = 1e3*field_scan(adi_dac, target_amps, bit_step, report=True)


                elif command=="sweep":
                    if len(input_list) != 3:
                        print("\tCommand needs 2 inputs:\n1) sweep width (mA)\n2) number of sweep steps")
                    else:
                        try:
                            amp_width = float(input_list[1])/1e3 # convert from mA
                            n_steps = int(input_list[2])
                        except:
                            print("amp_width/n_step must be convertible to float/int")
                            continue
                        true_current_mA = 1e3*field_sweep(adi_dac, amp_width, n_steps, report=True)

                    
                elif command=="laser":
                    # Take laser power measurement
                    laser_power_mW = 1e3*read_power(powermeter)

     
        except RuntimeError as e1:
            print(f"RunTimeError during execution: {e1}")
        except Exception as e2:
            print(f"Unhandled Exception during execution: {e2}")
        finally:
            print("\nClearing Caches, Shutting down safely...")
            magnet_shutdown(adi_dac)
            # Outer context manager will close resources/connections safely
        
    print("--- Context Manger closed. Main program complete ---")

