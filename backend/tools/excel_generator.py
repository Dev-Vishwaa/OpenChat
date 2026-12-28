from .office import generate


async def execute(python_code="", filename="spreadsheet", **kwargs):
    return await generate("xlsx", filename, python_code, **kwargs)
