import time

class Log:
    def __init__(self, step_count: int|None = None, message: str|None = None, level: str|None = None, timestamp = None, duration = None) -> None:
        self.step_count = step_count
        self.message = message
        self.level = level
        self.timestamp = timestamp
        self.duration = duration
    
    def to_string(self):
        if self.step_count is None and self.message is None and self.level is None and self.timestamp is None and self.duration is None:
            return ""
        return f"[{self.level}] {self.timestamp} " + (f"(Step {self.step_count})" if self.step_count else "") + f": {self.message}"

    def print(self):
        print(self.to_string())

    def write(self, log_path):
        with open(log_path, "a") as log_file:
            log_file.write(self.to_string() + "\n")



class Logger:
    def __init__(self, log_path: str) -> None:
        self.log_path = log_path
        self.last_timestamp = time.time()
        self.step_count = 0
        self.runtimes = {}

        # write empty log
        Log().write(log_path)

    def log(self, message:str, step: bool = False, level: str="INFO", verbosity:int=0, min_verbosity:int=1):
        """
        Saves the time difference between last and current step and logs an associated message
        """
        timestamp = time.time()
        log = Log(self.step_count if step else None, message, level, timestamp, timestamp - self.last_timestamp)
        self.runtimes[self.step_count] = log
        if verbosity >= min_verbosity:
            log.print()
        log.write(self.log_path)
        self.last_timestamp = time.time()
        if step:
            self.step_count += 1
        
        return log