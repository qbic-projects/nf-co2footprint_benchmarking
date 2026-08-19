from typing import Any, ClassVar


class Metadata:
    separator = "\t"
    headers: ClassVar[list[str]] = ["step", "label", "success", "data"]

    def __init__(self, step: int, label: str, success: bool, data) -> None:
        self.step = step
        self.label = label
        self.success = int(success)
        self.data = data

    @staticmethod
    def get_header() -> str:
        return Metadata.separator.join(Metadata.headers)

    def get_info(self):
        return [self.step, self.label, self.success, self.data]

    def to_string(self) -> str:
        return Metadata.separator.join([str(x) for x in self.get_info()])


class Metadata_Recorder:
    def __init__(self) -> None:
        self.metadata_path = None
        self.records = []
        self.step = 1

    def set_path(self, metadata_path: str, dump_records: bool = True):
        self.metadata_path = metadata_path

        # write header
        self.write(Metadata.get_header())

        if dump_records:
            while self.records:
                metadata = self.records.pop(0)
                self.write(metadata.to_string())

    def write(self, content: str):
        assert self.metadata_path is not None
        with open(self.metadata_path, "a") as log_file:
            log_file.write(content + "\n")

    def record(self, label: str, success: bool, data: Any = "-"):
        """
        Saves the time difference between last and current step and logs an associated message
        """
        metadata = Metadata(self.step, label, success, data)
        if self.metadata_path is not None:
            self.write(metadata.to_string())
        else:
            self.records.append(metadata)

        self.step += 1

        return metadata
