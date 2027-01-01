import base64
import io
import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from clipen.editing import ToolResult
from clipen.mcp_editing import EditingMcpServer, run_stdio
from clipen.projects import ProjectError


class FakeTools:
    def __init__(self, image=None):
        self.activated = 0
        self.calls = []
        self.image = image

    def activate(self):
        self.activated += 1

    def call(self, name, arguments):
        self.calls.append((name, arguments))
        if name == "hand_over" and arguments.get("summary") == "blocked":
            raise ProjectError("tool_not_allowed", "blocked", status_code=404)
        if name == "hand_over" and arguments.get("summary") == "crash":
            from clipen.rendering.custom_components import CustomRenderError

            raise CustomRenderError("custom_component_frame_timeout")
        images = () if self.image is None else (self.image,)
        return ToolResult({"ok": True}, images)


LISTED = [
    {"name": n, "description": n, "inputSchema": {"type": "object", "properties": {"kind": {"enum": ["a", "b"]}}}}
    for n in ("see", "hand_over")
]


def serving(tools):
    return EditingMcpServer(tools, LISTED, "clipen-film", "Start with see.")


class EditingMcpServerTests(unittest.TestCase):
    def test_a_turn_server_lists_and_runs_only_its_own_tools(self):
        tools = FakeTools()
        server = serving(tools)
        response = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
        listed = response["result"]["tools"]
        self.assertEqual([tool["name"] for tool in listed], ["see", "hand_over"])
        # A choice of words says that it is text: some AIs' programs drop a field that does not.
        self.assertEqual(listed[0]["inputSchema"]["properties"]["kind"]["type"], "string")
        self.assertNotIn("type", LISTED[0]["inputSchema"]["properties"]["kind"])
        refused = server.handle(
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "finish_edit", "arguments": {}}}
        )
        self.assertEqual(refused["error"]["message"], "Unknown tool")
        self.assertEqual(tools.calls, [])

    def test_stdio_initializes_calls_tool_and_embeds_local_image(self):
        with tempfile.TemporaryDirectory() as temporary:
            image = Path(temporary) / "frame.png"
            Image.new("RGB", (64, 36), (80, 130, 95)).save(image)
            tools = FakeTools(image)
            source = io.BytesIO(
                b'{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}\n'
                b'{"jsonrpc":"2.0","id":2,"method":"tools/call","params":'
                b'{"name":"see","arguments":{"candidate_id":"candidate-a"}}}\n'
            )
            destination = io.BytesIO()

            self.assertEqual(run_stdio(serving(tools), source, destination), 0)
            messages = [json.loads(line) for line in destination.getvalue().splitlines()]

        self.assertEqual(tools.activated, 1)
        self.assertEqual(messages[0]["result"]["serverInfo"]["name"], "clipen-film")
        content = messages[1]["result"]["content"]
        self.assertEqual([item["type"] for item in content], ["text", "image"])
        self.assertEqual(content[1]["mimeType"], "image/jpeg")

    def test_a_picture_is_bounded_before_it_reaches_the_ai(self):
        with tempfile.TemporaryDirectory() as temporary:
            image = Path(temporary) / "frame.png"
            Image.new("RGB", (2400, 1600), (80, 130, 95)).save(image)
            response = serving(FakeTools(image)).handle(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {
                        "name": "see",
                        "arguments": {"candidate_id": "candidate-a"},
                    },
                }
            )

        encoded = response["result"]["content"][1]
        self.assertEqual(encoded["mimeType"], "image/jpeg")
        self.assertLessEqual(len(base64.b64decode(encoded["data"])), 400 * 1024)

    def test_tool_error_is_a_tool_result_not_a_server_crash(self):
        response = serving(FakeTools()).handle(
            {
                "jsonrpc": "2.0",
                "id": 9,
                "method": "tools/call",
                "params": {"name": "hand_over", "arguments": {"summary": "blocked"}},
            }
        )
        self.assertTrue(response["result"]["isError"])
        self.assertIn("tool_not_allowed", response["result"]["content"][0]["text"])

    def test_an_unexpected_failure_is_reported_and_the_server_keeps_serving(self):
        server = serving(FakeTools())
        call = {"jsonrpc": "2.0", "method": "tools/call", "params": {"name": "hand_over"}}
        failed = server.handle({**call, "id": 1, "params": {**call["params"], "arguments": {"summary": "crash"}}})
        self.assertTrue(failed["result"]["isError"])
        self.assertIn("custom_component_frame_timeout", failed["result"]["content"][0]["text"])
        again = server.handle({**call, "id": 2, "params": {**call["params"], "arguments": {"summary": "ok"}}})
        self.assertFalse(again["result"]["isError"])

    def test_tools_it_does_not_list_never_reach_clipen(self):
        tools = FakeTools()
        response = serving(tools).handle(
            {"jsonrpc": "2.0", "id": 10, "method": "tools/call", "params": {"name": "invented_tool", "arguments": {}}}
        )
        self.assertEqual(response["error"]["code"], -32602)
        self.assertEqual(tools.calls, [])


if __name__ == "__main__":
    unittest.main()
