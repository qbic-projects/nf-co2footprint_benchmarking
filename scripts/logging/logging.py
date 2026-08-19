from datetime import datetime


class Log:
    def __init__(
        self,
        step_count: int | None = None,
        message: str | None = None,
        level: str | None = None,
        timestamp=None,
        duration=None,
    ) -> None:
        self.step_count = step_count
        self.message = message
        self.level = level
        self.timestamp = timestamp
        self.duration = duration

    def to_string(self):
        log = ""
        if self.timestamp is not None:
            log += f"{self.timestamp.strftime('%m.%d.%Y %H:%M:%S')} "
        if self.level is not None:
            log += f"[{self.level}] "
        if self.step_count is not None:
            log += f"(Step {self.step_count}) "
        if self.message is not None:
            log += f": {self.message}" if log else self.message
        return log

    def print(self):
        print(self.to_string())

    def write(self, log_path):
        with open(log_path, "a") as log_file:
            log_file.write(self.to_string() + "\n")


class Logger:
    def __init__(self, min_verbosity: int = 1) -> None:
        self.log_path = None
        self.last_timestamp = datetime.now()
        self.step_count = 0
        self.runtimes = {}
        self.records = []
        self.min_verbosity = min_verbosity

    def set_path(self, log_path: str, dump_records: bool = True):
        self.log_path = log_path

        # write header
        Log(
            message=f"\nLog start at {datetime.now().strftime('%d.%m.%Y %H:%M:%S')}\n"
        ).write(log_path)

        if dump_records:
            while self.records:
                log = self.records.pop(0)
                log.write(self.log_path)

    def record(self, log: Log):
        if self.log_path:
            log.write(self.log_path)
        else:
            self.records.append(log)

    def log(
        self, message: str, step: bool = False, level: str = "INFO", verbosity: int = 1
    ):
        """
        Saves the time difference between last and current step and logs an associated message
        """
        timestamp = datetime.now()
        log = Log(
            self.step_count if step else None,
            message,
            level,
            timestamp,
            timestamp - self.last_timestamp,
        )
        self.runtimes[self.step_count] = log
        if verbosity >= self.min_verbosity:
            log.print()
        self.record(log)
        self.last_timestamp = timestamp
        if step:
            self.step_count += 1

        return log


logger = Logger(min_verbosity=1)
