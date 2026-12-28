from .office import generate


async def execute(python_code="", filename="document", **kwargs):
    return await generate("docx", filename, python_code, **kwargs)
