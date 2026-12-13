"""Teaching breakpoints are DISABLED: attached() always returns False, so no `breakpoint()` ever pauses the app
and debugpy is not imported. (Original version backed up; restore it to use VS Code debug breakpoints again.)"""


def attached() -> bool:
    return False
