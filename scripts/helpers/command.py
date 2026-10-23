#!/usr/bin/env python


class BashCommand:
    """
    A class to construct command for shells.
    """

    def __init__(self, commands: list[list[str]]|None = None, options: dict[str, str]|None = None):
        self.commands = []
        if commands:
            self.commands = commands

        self.options =  {}
        if options:
            self.options = options

    def insert(self, command: list[str]|str, position:int = 0):
        if isinstance(command, str):
            command = command.split()
        self.commands.insert(position, command)
        
        return self

    def add(self, command: list[list[str]]|list[str]|str):
        if isinstance(command, str):
            command = command.split()
        if isinstance(command, list):
            if isinstance(command[0], str):
                self.commands.append(command)
            else:
                for sub_command in command:
                    self.add(sub_command)

        return self

    def to_string(self) -> str:
        cmd_lines = []
        for command in self.commands:
            cmd_elements = []
            for element in command:
                if element in self.options and self.options.get(element) is not None:
                    cmd_elements.append( element )
                    cmd_elements.append( self.options[element] )
                else:
                    formatted_element = element.format(**self.options)
                    cmd_elements.append( formatted_element )
            cmd_lines.append( " ".join(cmd_elements) )
        return "; ".join(cmd_lines)

    def clone(self):
        return BashCommand( [*self.commands], dict(**self.options) )