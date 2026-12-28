from .office import generate


async def execute(python_code="", filename="presentation", **kwargs):
    return await generate("pptx", filename, python_code, **kwargs)
