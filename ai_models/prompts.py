"""The exact prompts Model B was trained on. Changing the wording makes its answers worse."""
import re
SYSTEM_GEN = "You are a careful software engineer. Follow the requirement exactly. Reply with one Python code block and nothing else."


def cut(s, n): return s if len(s) <= n else s[:int(n * .7)] + "\n...\n" + s[-int(n * .3):]


def requirement(text, signature): return cut(text.strip(), 2400) + (f"\n\nInterface in solution.py: {signature}" if signature else "")


def code_prompt(req): return f"TASK: write solution.py\n\nREQUIREMENT\n{req}"


def tests_prompt(req): return f"TASK: write test_solution.py with pytest. Import from solution. Cover normal, boundary and error cases that the requirement states.\n\nREQUIREMENT\n{req}"


def heal_prompt(req, track, artifact, feedback):
    f = "solution.py" if track == "CODE" else "test_solution.py"
    return f"TASK: fix {f}. Return the whole corrected file.\n\nREQUIREMENT\n{req}\n\nCURRENT {f}\n{cut(artifact, 3000)}\n\nFEEDBACK\n{cut(feedback, 900)}"


def extract(text):
    m = re.search(r"```(?:python)?\s*\n(.*?)(?:```|\Z)", text, re.S)
    return (m.group(1) if m else text).strip()
