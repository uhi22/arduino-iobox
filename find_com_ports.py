import serial.tools.list_ports

def find_com_ports():
    ports = serial.tools.list_ports.comports()

    if not ports:
        print("No COM ports found.")
        return

    print(f"Found {len(ports)} COM port(s):\n")
    for port in sorted(ports):
        print(f"  Port:         {port.device}")
        print(f"  Description:  {port.description}")
        print(f"  Manufacturer: {port.manufacturer or 'N/A'}")
        print(f"  HWID:         {port.hwid}")
        print()

if __name__ == "__main__":
    find_com_ports()
    