import asyncio
from .code_executor import execute as execute_code

async def execute(query: str = "", filename: str = "", **kwargs) -> dict:
    """
    Convenience tool for analyzing tabular data (like CSV or Excel files) that have been mounted into the sandbox.
    It takes a natural language or technical query, converts it to python pandas code, and runs it via code_executor.
    
    Args:
        query (str): The specific question or analysis to perform (e.g., "Sum the revenue column").
        filename (str): The filename currently in the sandbox to analyze (e.g., "Q3-report.csv").
        **kwargs: Additional arguments.
        
    Returns:
        dict: The output of the analysis.
    """
    if not query or not filename:
        return {"error": "Both query and filename must be provided."}
        
    # We write a safe pandas boilerplate script that executes the query.
    # Note: In a fully autonomous loop, the LLM itself would generate this code.
    # This tool assumes the LLM is passing raw pandas code as the query, OR we wrap it.
    
    # If the query looks like raw python, just run it.
    code_to_run = query
    
    if "import pandas" not in code_to_run:
        code_to_run = f"""
import pandas as pd
import json
import sys

filename = "{filename}"
try:
    if filename.endswith('.csv'):
        df = pd.read_csv(filename)
    elif filename.endswith(('.xls', '.xlsx')):
        df = pd.read_excel(filename)
    else:
        print("Unsupported format for data analyzer.")
        sys.exit(1)
        
    # User query:
    {query}
    
except Exception as e:
    print(f"Error analyzing data: {{e}}")
"""

    return await execute_code(code=code_to_run, language="python")
