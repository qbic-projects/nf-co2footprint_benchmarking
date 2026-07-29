import os
import re
from typing import Optional
import asyncio
from datetime import datetime, timedelta
from bleak import BleakScanner

from spb012ble.device import VoltcraftSEM6000, DeviceNotFound, Mode

from scripts.logging.logging import logger


class Recorder:
    """
    A class to record the energy consumption with a Voltcraft SEM600.
    """

    def __init__(
        self,
        device_name: str,
        device_address: Optional[str] = None,
        testing: bool | None = None,
    ):
        self.currently_recording = []

        self.device_name = device_name
        self.device_address = device_address

        self.meter = None
        self.testing = testing

    async def connect_to_meter(
        self, device_name: Optional[str] = None, device_address: Optional[str] = None
    ):
        """
        Connect to the power meter.

        Args:
            device_name: Name of the device.
            device_address: address of the device
        """
        if self.testing:
            logger.log(
                "Just testing other stuff, not connecting to Wattmeter.",
                level="DEBUG",
                verbosity=0,
            )
            return self.meter

        device_name = device_name if device_name else self.device_name
        device_address = device_address if device_address else self.device_address

        # Step 1: Scan for devices
        if not device_address:
            logger.log("Scanning for BLE devices...", level="DEBUG", verbosity=0)
            devices = await BleakScanner.discover(timeout=5.0)

            for device in devices:
                if device.name and device_name in device.name:
                    device_name = device.name
                    device_address = device.address
                    break

            if not device_address:
                raise DeviceNotFound(
                    f"No device named '{device_name}' found in devices '{set([device.name for device in devices])}'."
                )

        if device_address:
            # Step 2: Connect using VoltcraftSEM6000
            logger.log(
                f"Connecting to device {device_name} ({device_address})...",
                level="DEBUG",
                verbosity=0,
            )
            self.meter = VoltcraftSEM6000(address=device_address)
            await self.meter.connect()
            logger.log("Connected!", level="DEBUG", verbosity=0)

            # Mostly optional – authenticate with default PIN
            success = await self.meter.authenticate("0000")
            if success:
                logger.log("Authenticated successfully!", level="DEBUG", verbosity=0)
            else:
                logger.log("Authentication failed!", level="DEBUG", verbosity=0)

            # Set mode to ON
            await self.meter.setMode(Mode.ON)
            logger.log("Switched ON.", level="DEBUG", verbosity=0)

        return self.meter

    def start(self, record_name: str):
        logger.log(f"Starting recording of {record_name}.", level="DEBUG", verbosity=0)
        self.currently_recording.append(record_name)

    def stop(self, record_name: str):
        logger.log(f"Stopping recording of {record_name}.", level="DEBUG", verbosity=0)
        self.currently_recording.remove(record_name)

    async def record_measurements(
        self,
        record_name: str,
        duration: str = "1m",
        interval: float = 0.5,
        export_path: str = "../out/measurements.tsv",
        meter: Optional[VoltcraftSEM6000] = None,
    ) -> str:
        """
        Record power/energy data from a Voltcraft SEM6000 at fixed time intervals.

        Args:
            duration: Total recording time, e.g. '1h10m', '45m', '30s'.
            interval: Seconds between measurements (sampling period).
                    The loop keeps real-time alignment and skips
                    sleeping if measurements take longer than expected.
            export_path: Path of the TSV output file (created if needed).
            meter: Optional VoltcraftSEM6000 instance; defaults to self.meter.

        Returns:
            Path to the TSV file with one row per measurement.

        Raises:
            Exception if no meter is available.
            ValueError if duration format is invalid.
        """
        meter = meter if meter else self.meter
        if not meter:
            if self.testing:
                logger.log("Just testing, no measuring.", level="DEBUG", verbosity=0)
                return ""
            raise Exception("No meter defined.")

        # Parse duration string
        pattern = re.compile(
            r"((?P<hours>\d+)h)?((?P<minutes>\d+)m)?((?P<seconds>\d+)s)?"
        )
        match = pattern.fullmatch(duration)
        if not match:
            raise ValueError(f"Invalid duration format: {duration}")
        parts = match.groupdict()
        run_duration = timedelta(
            hours=int(parts["hours"] or 0),
            minutes=int(parts["minutes"] or 0),
            seconds=int(parts["seconds"] or 0),
        )

        # Enure directory is existent
        os.makedirs(os.path.dirname(export_path), exist_ok=True)

        # Write header to TSV
        columns = [
            "timestamp",
            "on",
            "power_mW",
            "voltage_V",
            "current_mA",
            "frequency_Hz",
            "powerFactor",
            "totalEnergy_Wh",
        ]
        with open(export_path, "w") as f:
            f.write("\t".join(columns) + "\n")

        next_time = datetime.now()

        end_time = datetime.now() + run_duration
        while datetime.now() < end_time and record_name in self.currently_recording:
            try:
                (
                    stamp,
                    onOff,
                    power,
                    voltage,
                    current,
                    frequency,
                    powerFactor,
                    totalEnergy,
                ) = await meter.measure()
                row = [
                    stamp.isoformat(),
                    onOff,
                    power,
                    voltage,
                    current,
                    frequency,
                    powerFactor,
                    totalEnergy,
                ]

                # Append to TSV
                with open(export_path, "a") as f:
                    f.write("\t".join(map(str, row)) + "\n")
            except asyncio.TimeoutError:
                # Skip missed measurement
                pass

            # Wait until the next absolute time
            next_time += timedelta(seconds=interval)
            now = datetime.now()
            sleep_time = (next_time - now).total_seconds()
            if sleep_time > 0:
                await asyncio.sleep(sleep_time)
            else:
                # We're behind schedule, immediately continue
                next_time = now

        return export_path

    async def disconnect(self, meter: Optional[VoltcraftSEM6000] = None):
        """
        Disconnect from the metering device.

        Args
            meter: The power meter.

        Returns:
            True for successful disconnect, False for none-successfull disconnect attempt, None for no meter or configured client.
        """
        meter = meter if meter else self.meter
        if meter and meter.client:
            logger.log("Disconnecting.", level="DEBUG", verbosity=0)
            return await meter.client.disconnect()
        else:
            return None
