class TaskError(Exception):
    def __init__(self, code, path, message, exit_code=2):
        super().__init__(message)
        self.code = code
        self.path = str(path)
        self.message = message
        self.exit_code = exit_code

    def issue(self):
        return {"code": self.code, "path": self.path, "message": self.message}
