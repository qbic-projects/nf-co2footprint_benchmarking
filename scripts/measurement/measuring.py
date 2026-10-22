#!/usr/bin/env python

import asyncio
import json
import os
import re
import subprocess
from datetime import datetime, timedelta

from paramiko import SSHClient
import paramiko
from scp import SCPClient, SCPException
from bleak import BleakScanner
from nbconvert import export
from scripts.helpers.command import BashCommand
from spb012ble.device import DeviceNotFound, Mode, VoltcraftSEM6000

from scripts.logging.logging import logger

from .Recorder import Recorder


async def scan_for_devices(search_name: str, device_address: str | None = None):
    device_name = None
    if not device_address:
        logger.log("Scanning for BLE devices...")
        devices = await BleakScanner.discover(timeout=5.0)

        for device in devices:
            if device.name and search_name in device.name:
                device_name = device.name
                device_address = device.address
                break

        if not device_address:
            raise DeviceNotFound(f"No device named '{search_name}' found.")

    return device_address, device_name


async def list_all_devices():
    devices = await BleakScanner.discover()
    for d in devices:
        logger.log(str(d))


async def connect_to_device(
    device_address: str | None = None, device_name: str | None = None
):
    if device_address:
        # Step 2: Connect using VoltcraftSEM6000
        logger.log(f"Connecting to device {device_name} ({device_address})...")
        meter = VoltcraftSEM6000(address=device_address)
        await meter.connect()
        logger.log("Connected!")

        await meter.setMode(Mode.ON)
        logger.log("Switched ON.")
    else:
        raise ValueError("No device given.")

    return meter


async def record_measurements(
    meter: VoltcraftSEM6000,
    duration: str,
    interval: float = 0.5,
    export_path: str = "../out/measurements.tsv",
) -> str:
    """
    Record measurements from the meter for a specified duration.

    Args:
        meter: Connected VoltcraftSEM6000 instance
        duration: Duration string in format '1h10m', '45m', '30s', etc.

    Returns:
        String of export path.
    """
    # Parse duration string
    logger.log(
        f"Recording Wattmeter measurements at {export_path}",
        level="DEBUG",
        verbosity=0,
    )
    pattern = re.compile(r"((?P<hours>\d+)h)?((?P<minutes>\d+)m)?((?P<seconds>\d+)s)?")
    match = pattern.fullmatch(duration)
    if not match:
        raise ValueError(f"Invalid duration format: {duration}")
    parts = match.groupdict()
    run_duration = timedelta(
        hours=int(parts["hours"] or 0),
        minutes=int(parts["minutes"] or 0),
        seconds=int(parts["seconds"] or 0),
    )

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
    while datetime.now() < end_time:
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
        except TimeoutError:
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


async def test_connection(ssh_pass: list[str], user: str, address: str):
    command = ssh_pass + ["ssh", f"{user}@{address}", "echo", "Hello there!"]
    process = await asyncio.create_subprocess_exec(
        *command, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
    )
    return process


def modify_threads(config: str, threads: int):
    """
    Adds a line that overrides previous thread statements.
    """
    if threads > 0:
        return config + f"\nprocess.cpus = {threads}"
    else:
        return config


def modify_plugin_usage(config: str, use_plugin: bool = True):
    """
    Remove co2plugin from config, if it should not be used.
    """
    if not use_plugin:
        lines = config.splitlines()
        lines = [line for line in lines if "nf-co2footprint@" not in line]
        return "\n".join(lines)
    else:
        return config


class Runner:
    def __init__(
        self, recorder: Recorder, user: str, address: str, password: str|None, ssh_key_path: str|None, ssh_pass: list[str]
    ) -> None:
        self.recorder = recorder
        self.user = user
        self.address = address
        self.password = password
        self.ssh_key_path = ssh_key_path
        self.ssh_pass = ssh_pass
        self.ssh_cmd = ssh_pass + ["ssh", f"{user}@{address}"]

    async def get_cpu_list(self, cores: int, threads: int) -> list[str]:
        """
        Return a list of logical CPU IDs of length `threads`,
        selecting CPUs either with or without hyperthreading.
        args:
            cores: Number of physical cores
            threads: Number of threads
        """
        assert threads >= cores, (
            f"The number of threads ({threads}) must be greater or equal to the number of cores ({cores})."
        )
        remaining_threads = threads - cores
        cpu_list = []
        for cpu_id in range(cores):
            sibling_path = (
                f"/sys/devices/system/cpu/cpu{cpu_id}/topology/thread_siblings_list"
            )
            command = self.ssh_cmd + ["cat", sibling_path]
            process = await asyncio.create_subprocess_exec(
                *command, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
            )
            stdout, stderr = await process.communicate()
            if process.returncode != 0:
                raise RuntimeError(
                    f"Failed fetch thread siblings of `{sibling_path}`. (exit code {process.returncode})"
                    + f"\nSTDOUT: {stdout.decode()}\nSTDERR:{stderr.decode()}"
                )
            siblings = stdout.decode().strip().split(",")

            # Add first virtual core
            cpu_list += [siblings.pop(0)]

            # Add all virtual cores from a physical core until mutithreading is satisfied
            if remaining_threads > 0:
                while len(siblings) > remaining_threads:
                    siblings.pop()
                cpu_list += siblings
                remaining_threads -= len(siblings)

        if remaining_threads:
            logger.log(
                f"Not enough virtual cores in requested {cores} physical cores. Remaining threads: {remaining_threads} ",
                level="WARNING",
            )

        return cpu_list

    async def execute_remote_command(
        self,
        command: str|BashCommand,
        input: str | None = None,
        prev_stdout: str = "",
        prev_stderr: str = "",
    ) -> tuple[str, str]:
        if isinstance(command, BashCommand):
            command = command.to_string()
        logger.log(f"Executing remote command: {command}", level="DEBUG", verbosity=0)
        exec_cmd = self.ssh_cmd + [command]
        process = await asyncio.create_subprocess_exec(
            *exec_cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            stdin=asyncio.subprocess.PIPE,
        )
        if input:
            stdout, stderr = await process.communicate(input=input.encode())
        else:
            stdout, stderr = await process.communicate()

        if process.returncode != 0:
            error = (
                f"❌ Error while configuring environment with code {process.returncode}:"
                + "\nSTDOUT:\n"
                + stdout.decode()
                + "\nSTDERR:\n"
                + stderr.decode()
                + "\n"
            )
            raise Exception(f"Command {command} finished with error.\n{error}")

        return prev_stdout + stdout.decode(), prev_stderr + stderr.decode()

    async def configure_environment(
        self,
        pipeline: dict,
        remote_run_dir: str,
        config: str | None,
        remote_nextflow_home: str,
        config_name: str = "nextflow.config",
        clean_start: bool = True,
        pull_state: str = "pull",
        out_dir: str = "out",
        turbostat: str | None = None
    ) -> tuple[str, str]:
        """
        Configure the remote run directory to suit the needs for the run.
        """
        # Commands
        setup_cmd = BashCommand(
            [
                ["mkdir", "-p", remote_run_dir],
                ["cd", remote_run_dir],
                ["export", f'PATH="{remote_nextflow_home}:$PATH"']
            ]
        )

        clean_cmd = setup_cmd.clone().add(
            [
                ["nextflow", "log", "-q", "|", "while", "IFS=", "read", "-r", "run_name"],
                ["do", "nextflow", "clean", "-quiet", "-force", "-keep-logs", "$run_name"],
                ["line=$(cat .nextflow/history | grep $run_name)"],
                ['history=$(sed "/$line/d" .nextflow/history)'],
                ["echo $history >| .nextflow/history"],
                ["echo $line >> .nextflow/history.bak"],
                ["done"]
            ]
        )

        pull_cmd = setup_cmd.clone().add(
            [ ["nextflow", "pull", f"{pipeline['repo']}/{pipeline['name']}", "-r"] ],
        )
        pull_cmd.options = {"-r": pipeline['revision']}

        inspect_cmd = setup_cmd.clone().add( ["nextflow", "inspect", "-concretize", "-ignore-errors", f"{pipeline['repo']}/{pipeline['name']}", "-r", "-format", "json"])           
        inspect_cmd.options = {"-r": pipeline['revision']}

        drop_cmd = setup_cmd.clone().add(["nextflow", "drop", f"{pipeline['repo']}/{pipeline['name']}"])

        config_cmd = setup_cmd.clone().add( [
            ["mkdir", "-p", f"{remote_run_dir}/configs"],
            ["cat", ">", f"{remote_run_dir}/configs/{config_name}"]
        ] )
        turbostat_cmd = setup_cmd.clone().add( [
            ["cat", ">", f"{remote_run_dir}/measure_PkgWatt.sh"], ["chmod", "+x", f"{remote_run_dir}/measure_PkgWatt.sh"]
        ] )
        out_dir_cmd = setup_cmd.clone().add( ["mkdir", "-p", out_dir] )

        # Collection of executed commands
        stdout, stderr = "", ""
        if clean_start:
            stdout, stderr = await self.execute_remote_command(
                clean_cmd.to_string(), prev_stdout=stdout, prev_stderr=stderr
            )
        if "pull" in pull_state:
            stdout, stderr = await self.execute_remote_command(
                pull_cmd.to_string(), prev_stdout=stdout, prev_stderr=stderr
            )
        if "inspect" in pull_state:
            stdout, stderr = await self.execute_remote_command(
                inspect_cmd.to_string(), prev_stdout=stdout, prev_stderr=stderr
            )
            json_string = ""
            try:
                json_brackets = 0
                for line in stdout.splitlines():
                    if "{" in line:
                        json_brackets += 1
                    if json_brackets > 0:
                        json_string += line
                    if "}" in line:
                        json_brackets -= 1
                inspection = json.loads(json_string)
            except Exception as e:
                logger.log(
                    f"❌ Error while parsing inspection output. JSON String:\n{json_string}\nSTDOUT:\n{stdout}\nSTDERR:\n{stderr}",
                    level="ERROR",
                    verbosity=2,
                )
                raise e
            if "processes" not in inspection:
                logger.log(
                    f"⚠️  No processes found in inspection output. Inspection:\n{inspection}\nSTDOUT:\n{stdout}\nSTDERR:\n{stderr}",
                    level="WARNING",
                    verbosity=2,
                )
                inspection["processes"] = []
            for process in inspection.get("processes"):
                container = process.get("container", None)
                if container:
                    apptainer_cmd = setup_cmd.clone().add( ["apptainer", "pull", "-F", f"docker://{container}"] )
                    stdout, stderr = await self.execute_remote_command(
                        apptainer_cmd.to_string(), prev_stdout=stdout, prev_stderr=stderr
                    )
                else:
                    logger.log(
                        f"⚠️  No container found for process `{process.get('name', 'unknown')}`. STDOUT:\n{stdout}\nSTDERR:\n{stderr}",
                        level="WARNING",
                        verbosity=2,
                    )
        if "drop" in pull_state:
            stdout, stderr = await self.execute_remote_command(
                drop_cmd.to_string(), prev_stdout=stdout, prev_stderr=stderr
            )
        if config is not None:
            stdout, stderr = await self.execute_remote_command(
                config_cmd.to_string(), input=config, prev_stdout=stdout, prev_stderr=stderr
            )
        if turbostat:
            stdout, stderr = await self.execute_remote_command(
                turbostat_cmd.to_string(), input=turbostat, prev_stdout=stdout, prev_stderr=stderr
            )
        if out_dir:
            stdout, stderr = await self.execute_remote_command(
                out_dir_cmd.to_string(), prev_stdout=stdout, prev_stderr=stderr
            )

        return stdout, stderr

    async def measure_over_time(
        self,
        measurement_out_folder: str,
        duration: str = "1h",
        name: str = "idle",
        cmd: str | None = None,
        timestamp=None,
        file_prefix: str | None = None,
    ):
        """
        Continuously record power/energy measurements for a given duration.

        Args:
            measurement_out_folder: Local base folder to store the measurement file.
            duration: How long to record (e.g. "1h", "30m").
            name: Label for this measurement run; used as subfolder and file prefix.
            cmd: A command that is to be executed while measuring.

        Returns:
            Path to the exported .tsv measurement file.
        """
        if timestamp is None:
            timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        # Create a timestamped export path inside <measurement_out_folder>/<name>/
        export_prefix = file_prefix or name
        export_path = os.path.join(
            measurement_out_folder, name, f"{export_prefix}_{timestamp}.tsv"
        )

        # Run the recorder for the given duration and store the result
        measure_task = asyncio.create_task(
            self.recorder.record_measurements(
                record_name=timestamp,
                duration=duration,
                interval=0.5,
                export_path=export_path,
            )
        )
        if cmd:
            try:
                command = self.ssh_cmd + [f"{cmd}; exit"]
                self.recorder.start(timestamp)
                process = await asyncio.create_subprocess_exec(
                    *command,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                stdout, stderr = await process.communicate()

                # Stop recording as soon as the pipeline ends
                self.recorder.stop(timestamp)

                if process.returncode != 0:
                    logger.log(
                        f"❌ Failed with code {process.returncode}:"
                        + "\n\nSTDOUT:\n"
                        + stdout.decode()
                        + "\n\nSTDERR:\n"
                        + stderr.decode(),
                        level="ERROR",
                    )

                # Wait until energy recording finishes and reset the flag
                export_path = await measure_task
            finally:
                # Ensure the measurement task is cancelled if an error occurs
                measure_task.cancel()
        else:
            export_path = await measure_task

        return export_path

    # Prepare execution
    async def execute_pipeline_run(
        self,
        pipeline: dict[str, str],
        remote_run_dir: str,
        remote_nextflow_home: str,
        export_dir: str,
        config: str = "",
        turbostat: str | None = None,
        clean_start: bool = True,
        pull_state: str = "pull",
        cores: int = 0,
        threads: int = 0,
        rapl_cmd: str
        | None = "perf stat -e power/energy-pkg/,power/energy-cores/,power/energy-ram/",
        timestamp: str = datetime.now().strftime("%Y-%m-%d_%H-%M-%S"),
        experimental: bool = False,
        extra_variables: dict[str, str] | None = None,
    ):
        """
        Launch a pipeline on a remote server and record power/energy usage until it finishes.

        Args:
            pipeline: Dict with at least keys 'name' and 'cmd' describing the pipeline name and the command to run.
            remote_run_dir: Directory on the remote host where the pipeline will run.
            remote_nextflow_home: Remote  path to folder with nextflow executable (for PATH export).
            export_dir: Local folder where measurements are stored.
            config: Nextflow config file as a string
            clean_start: Whether all files (except nextflow.config) should be deleted before the run to ensure that nothing is cached.
            pull_state: State of the pipeline at execution.
            cores: Number of cores to be used.
            threads: Number of threads to be used.
            rapl_cmd: The command that is to be executed to do RAPL measurements.
            timestamp: A timestamp for files.
            experimental: Whether to use the experimental Nextflow version (nextflow_experimental) must be defined.
            extra_variables: Extra environment variables.
        """
        if extra_variables is None:
            extra_variables = {}
        # Add universal timestamp to config
        modified_config = (
            f"params.trace_report_suffix = '{timestamp}'" + "\n\n" + config
        )

        # Define file names
        config_name = f"config_{timestamp}.config"
        export_path = os.path.join(export_dir, f"wattmeter_{timestamp}.tsv")

        # Define commands
        nextflow_cmd = "nextflow_experimental" if experimental else "nextflow"
        pipeline_cmd = BashCommand(
            [
                [nextflow_cmd, "-log", "run", f"{pipeline['repo']}/{pipeline['name']}", "-r", "-profile", "-c", "--outdir", "out"]
            ],
            {
                "-log": f"out/pipeline_info/log_{timestamp}.log",
                "-r": pipeline['revision'],
                "-profile": ','.join( [pipeline['test_set'], pipeline['containerization']] ),
                "-c": f"configs/{config_name}",
            }
        )

        if cores > 0:
            threads_list = await self.get_cpu_list(cores, threads)
            pipeline_cmd.commands[0] = ["taskset", "--cpu-list", ','.join(threads_list)] + pipeline_cmd.commands[0]
        if rapl_cmd:
            pipeline_cmd.commands[0] = [rapl_cmd, "-o", f"out/rapl_energy_{timestamp}.txt"] + pipeline_cmd.commands[0]
            if "measure_PkgWatt" not in rapl_cmd:
                turbostat = None

        # Define the pipeline command
        exports = [f"export {key}={value}" for key, value in extra_variables.items()] + [f'export PATH="{remote_nextflow_home}:$HOME/.local/bin:$PATH"']
        command = "; ".join(
            [
                f"cd {remote_run_dir}",
                *exports,
                pipeline_cmd.to_string(),
                "exit",
            ]
        )

        logger.log(
            f"Configuring environment for pipeline `{pipeline['name']}` on remote server...",
            level="DEBUG",
            verbosity=0,
        )
        await self.configure_environment(
            pipeline,
            remote_run_dir,
            modified_config,
            remote_nextflow_home,
            config_name,
            clean_start,
            pull_state,
            "out",
            turbostat,
        )

        logger.log(f"\nExecuting {pipeline_cmd.to_string()} on remote.")
        # Start recording energy in the background for up to 48 hours
        measure_task = asyncio.create_task(
            self.recorder.record_measurements(
                record_name=timestamp,
                duration="48h",
                interval=0.5,
                export_path=export_path,
            )
        )
        try:
            # Enable recording and execute the pipeline command
            self.recorder.start(timestamp)

            await self.execute_remote_command(command)

            # Stop recording as soon as the pipeline ends
            self.recorder.stop(timestamp)

            # Wait until energy recording finishes and reset the flag
            exported_path = await measure_task
        finally:
            # Ensure the measurement task is cancelled if an error occurs
            measure_task.cancel()

        return exported_path

    async def measure_pipeline(
        self,
        pipeline: dict[str, str],
        remote_run_dir: str,
        remote_nextflow_home: str,
        local_target_dir: str,
        config: str = "",
        turbostat: str | None = None,
        clean_start: bool = True,
        pull_state: str = "pull",
        cores: int = 0,
        threads: int = 0,
        rapl_cmd: str
        | None = "perf stat -e power/energy-pkg/,power/energy-cores/,power/energy-ram/",
        retries: int = 1,
        timestamps: list[str] | None = None,
        experimental: bool = False,
        extra_variables: dict[str, str] | None = None,
    ) -> tuple[str, list, list]:
        """
        Launch pipline on a remote server and record power/energy usage until it finishes. Can launch multiple parallel instances of the same workflow.

        Args:
            pipeline: Dict with at least keys 'name' and 'cmd' describing the pipeline name and the command to run.
            remote_run_dir: Directory on the remote host where the pipeline will run.
            remote_nextflow_home: Remote  path to folder with nextflow executable (for PATH export).
            local_target_dir: Local base folder where measurements are stored.
            config: Nextflow config file as a string
            clean_start: Whether all files (except nextflow.config) should be deleted before the run to ensure that nothing is cached.
            pull_state: State of the pipeline at execution.
            cores: Number of cores to be used.
            threads: Number of threads to be used.
            rapl_cmd: The command that is to be executed to do RAPL measurements.
            retries: Number of reties in case of failure.
            timestamp: Timestamps for files.
            experimental: Whether to use the experimental Nextflow version (nextflow_experimental) must be defined.
            extra_variables: Extra environment variables.

        Returns:
            Path to the local storage folder and fetch globs for the files on remote.

        Raises:
            Exception: If any failure occurs. Retires a fixed number of times.
        """
        if timestamps is None:
            timestamps = [datetime.now().strftime("%Y-%m-%d_%H-%M-%S")]
        if extra_variables is None:
            extra_variables = {}

        # Prepare a local file path for energy measurements
        export_dir = os.path.join(local_target_dir, "pipelines", pipeline["name"])
        os.makedirs(export_dir, exist_ok=True)

        file_globs: list[str] = []
        exceptions = []
        try:
            
            futures: list = []
            for timestamp in timestamps:

                # Define glob requests that should fetch the correct result files
                file_globs.append(f"pipeline_info/execution_trace_{timestamp}*")
                file_globs.append(f"pipeline_info/log_{timestamp}.log")
                if "id 'nf-co2footprint" in config:
                    file_globs.append(f"pipeline_info/co2footprint_trace_{timestamp}*")
                    file_globs.append(f"pipeline_info/co2footprint_data_{timestamp}*")
                    file_globs.append(f"pipeline_info/co2footprint_report_{timestamp}*")
                if rapl_cmd:
                    file_globs.append(f"rapl_energy_{timestamp}*")

                # Execute pipeline
                futures.append(
                    self.execute_pipeline_run(
                        pipeline,
                        remote_run_dir,
                        remote_nextflow_home,
                        export_dir,
                        config,
                        turbostat,
                        clean_start,
                        pull_state,
                        cores,
                        threads,
                        rapl_cmd,
                        timestamp,
                        experimental,
                        extra_variables,
                    )
                )

            # Parallel execution of pipelines
            await asyncio.gather(*futures)

        except Exception as exception:
            exceptions.append(exception)
            # Retry if pipeline fails
            if retries > 0:
                logger.log(
                    f"Pipeline run failed with exception `{exception!s}`, retrying in 1 min.",
                    level="ERROR",
                )
                await asyncio.sleep(60)
                return await self.measure_pipeline(
                    pipeline,
                    remote_run_dir,
                    remote_nextflow_home,
                    local_target_dir,
                    config,
                    turbostat,
                    clean_start,
                    pull_state,
                    cores,
                    threads,
                    rapl_cmd,
                    retries - 1,
                    timestamps,
                    experimental,
                    extra_variables
                )
        
        fetch_globs = [f"{remote_run_dir}/out/{file_glob}" for file_glob in file_globs]

        return export_dir, fetch_globs, exceptions

    def fetch_remote_files(
        self,
        target_dir: str,
        fetch_globs: list[str],
    ):
        """
        Copy nf-co2footprint trace files and Nextflow execution trace files
        from the remote server to the local machine.

        Args:
            target_dir: Local directory on your machine where the copied
                files will be stored.
            pipeline: Dict with at least key 'name' to locate and name results locally.
            fetch_globs: Glob expressions to search for remote files,
                e.g. "/home-link/<user>/measurements/*trace_file*".

        Raises:
            RuntimeError: If the rsync copy fails.
        """
        os.makedirs(target_dir, exist_ok=True)

        with SSHClient() as ssh:
            ssh.load_system_host_keys()
            ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
            ssh.connect(hostname=self.address, username=self.user, password=self.password, key_filename=self.ssh_key_path)

            transport = ssh.get_transport()
            assert transport is not None
            with SCPClient(transport, sanitize=lambda x: x) as scp:
                failed_globs = []
                for fetch_glob in fetch_globs:
                    try:
                        scp.get(fetch_glob, target_dir)
                    except SCPException:
                        failed_globs.append(fetch_glob)

        if failed_globs:
            logger.log(
                f"Fetching failed for the following globs: {failed_globs}",
                level="ERROR"
            )


    def clean_remote_files(self, delete_glob: str):
        """
        Clean remote directories to avoid the duplication of files.

        Args:
            delete_glob: Glob expression to search for remote files,
                e.g. "/home-link/<user>/measurements/*trace_file*".
        """
        process = subprocess.Popen(self.ssh_cmd + ["rm", "-rf", delete_glob])
        process.wait()

        if process.returncode != 0:
            raise RuntimeError(
                f"Failed to remove `{delete_glob}`. (exit code {process.returncode})"
            )

        # No explicit return → returns None on success


async def main():
    device_address, device_name = await scan_for_devices(
        search_name="SEM6000"
    )  # , device_address="AA:BB:CC:DD:EE:FF")

    meter = await connect_to_device(device_address, device_name)

    out_path = await record_measurements(meter, "1min", 0.5, "example_measurments.tsv")
    logger.log(f"Results in: {out_path}")


if __name__ == "__main__":
    asyncio.run(main())
