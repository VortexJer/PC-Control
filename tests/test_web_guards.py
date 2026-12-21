"""A browser tab obeys the same rules as a window: pause, permission for protected pages (also the ones a click leads to),
confirmation of delicate buttons clicked by coordinates, and a final line break pressing Enter. The extension is replaced."""
from unittest.mock import patch

from pc_control import hook, perm, policy, web

page = {"title": "Tienda · shop.test/"}
steps = []


def hub(method, params, timeout=60):
    if method == "tabs":
        return f"7 {page['title']} [active]"
    if method == "js":
        return "Pay now"
    if method == "do":
        steps.append(params["steps"])
        if any("e9" in s for s in params["steps"]):              # that link leads to the bank
            page["title"] = "My bank account · bank.test/"
            return "Balance 1.234"
    return "e1 textbox \"Search\""


def raises(kind, **args):
    try:
        web.run(kind, {"window": "tab:7", **args})
    except (policy.NeedsPermission, PermissionError) as e:
        return e
    return None


with patch.object(web, "call", hub), patch.object(web, "available", return_value=True), patch.object(policy, "mode", return_value="auto"):
    web._SEEN[7] = {"e1": ' textbox "Search"', "e9": ' link "Next"'}

    def paused():
        raise PermissionError("PC-Control is paused (PAUSE).")

    for tool, args in (("look", {}), ("click", {"target": "e1"}), ("open_app", {"command": "https://shop.test"}), ("steps", {"todo": [{"do": "look"}]})):
        try:
            web.run(tool, {"window": "tab:7", **args}, guard=paused); raise AssertionError(f"{tool} ran while paused")
        except PermissionError as e:
            assert "paused" in str(e), e
    assert not steps, steps

    assert isinstance(raises("click", target="10,10"), policy.NeedsPermission), "a Pay button clicked by coordinates"
    assert not steps, steps

    web.run("type", {"window": "tab:7", "target": "e1", "text": "zapatos\n"})
    assert steps.pop() == ["append e1 zapatos", "key Enter"]
    web.run("type", {"window": "tab:7", "target": "e1", "text": "a\nb"})
    assert steps.pop() == ["append e1 a\nb"]

    out = web.run("click", {"window": "tab:7", "target": "e9"})              # done, but the bank page is not shown
    assert "protected" in out and "1.234" not in out, out
    assert isinstance(raises("look"), policy.NeedsPermission), "reading the bank page asks first"
    assert web.run("look", {"window": "tab:7"}, confirm=True)
    web._SEEN.clear()

# the Claude Code hook must still ask what the server marked as pending for a tab
call = {"tool_name": "mcp__PC-Control__click", "tool_input": {"window": "tab:7", "target": "10,10"}}
with patch.object(policy, "mode", return_value="auto"), patch.object(perm, "take", return_value="=Claude wants to press Pay. Allow?"), \
        patch.object(perm, "fresh", return_value=False):
    assert hook.decide(call, commit=False) == "Claude wants to press Pay. Allow?", "a tab's delicate action is never asked"
print("PASS web guards")
