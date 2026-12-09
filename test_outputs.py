import base64
import json
import os
import pathlib
import tempfile
import unittest
import uuid
import zlib
import struct
from unittest.mock import Mock, patch

import bridge


class OutputTest(unittest.TestCase):
    def test_fetch_saves_loose_or_project_output_without_forwarding_local_folder(self):
        rid = str(uuid.uuid4())
        def chunk(kind, body):
            return struct.pack(">I",len(body))+kind+body+struct.pack(">I",zlib.crc32(kind+body))
        png = (b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",1,1,8,6,0,0,0))
               +chunk(b"IDAT",zlib.compress(bytes(5)))+chunk(b"IEND",b""))
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {
            "OMNIROUTE_IMAGE_EXPORT_DIR": temp, "OMNIROUTE_IMAGE_OUTPUT_DIR":temp+"/cache", "OMNIROUTE_IMAGE_CLIENT": "claude-desktop"
        }):
            for folder in (None, "Palm Reader"):
                sid = str(uuid.uuid4())
                args = {"ticket": sid + ":" + rid}
                if folder:
                    args["project_folder"] = folder
                result = {"content": [
                    {"type":"text", "text":json.dumps({"ticket":args["ticket"],"request_id":rid,"session_id":sid})},
                    {"type":"image","mimeType":"image/png","data":base64.b64encode(png).decode()}
                ]}
                send = Mock()
                with patch.object(bridge, "local_result", return_value=result) as cached:
                    bridge.handle({"id":1,"method":"tools/call","params":{"name":"fetch_image","arguments":args}},send)
                    self.assertNotIn("project_folder", cached.call_args.args[0]["params"]["arguments"])
                info=json.loads(send.call_args.args[0]["result"]["content"][0]["text"])
                dest=pathlib.Path(temp)/(folder or "")/(sid+"_"+rid+".png")
                self.assertEqual(info["output_path"],str(dest))
                self.assertEqual(dest.read_bytes(), png)
                bridge.export_result(result, pathlib.Path(temp))
                self.assertEqual(json.loads(result["content"][0]["text"])["output_path"], str(dest))
                result["content"][1]["data"] = base64.b64encode(b"invalid").decode()
                dest.unlink()
                bridge.export_result(result, pathlib.Path(temp))
                self.assertFalse(dest.exists())
                self.assertIn("Export unavailable",result["content"][-1]["text"])

    def test_rejects_paths_outside_output_root(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {"OMNIROUTE_IMAGE_EXPORT_DIR":temp}):
            (pathlib.Path(temp)/"link").symlink_to(pathlib.Path(temp).parent)
            for folder in ("../outside", "/tmp", "link"):
                send=Mock()
                with patch.object(bridge,"remote_call") as remote:
                    bridge.handle({"id":2,"method":"tools/call","params":{"name":"fetch_image","arguments":{"ticket":"x","project_folder":folder}}},send)
                    self.assertFalse(remote.called)
                    self.assertTrue(send.call_args.args[0]["result"]["isError"])

    def test_binding_survives_connection_loss_and_cache_cleanup(self):
        import io
        import shutil
        sid, rid = str(uuid.uuid4()), str(uuid.uuid4())
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {
            "OMNIROUTE_IMAGE_OUTPUT_DIR":temp, "OMNIROUTE_IMAGE_CLIENT":"claude-desktop", "OMNIROUTE_IMAGE_SSH_HOST":"worker"
        }):
            process=Mock(stdin=Mock(),stdout=io.StringIO(""))
            with patch.object(bridge.subprocess, "Popen", return_value=process):
                with self.assertRaisesRegex(RuntimeError, sid + ":" + rid):
                    bridge.remote_call({"method":"tools/call","params":{"name":"generate_image",
                        "arguments":{"session_id":sid,"request_id":rid,"prompt":"demo"}}}, Mock(), "Palm")
            sessions=bridge.client_root()/"sessions"/sid
            sessions.mkdir(parents=True)
            shutil.rmtree(sessions)
            self.assertEqual(bridge.bind_project(sid,rid,""),"Palm")

    def test_concurrent_fetches_observe_one_destination(self):
        from concurrent.futures import ThreadPoolExecutor
        sid,rid = str(uuid.uuid4()),str(uuid.uuid4())
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {
            "OMNIROUTE_IMAGE_OUTPUT_DIR":temp, "OMNIROUTE_IMAGE_CLIENT":"opencode"
        }):
            with ThreadPoolExecutor(4) as pool:
                results=list(pool.map(lambda _: bridge.bind_project(sid,rid,"A"),range(8)))
            self.assertEqual(results,["A"]*8)

    def test_project_is_advertised_on_normal_entry_points(self):
        with patch.dict(os.environ, {"OMNIROUTE_IMAGE_EXPORT_DIR":"/tmp/images",
                                     "OMNIROUTE_IMAGE_CLIENT":"claude-desktop"}):
            send=Mock()
            bridge.handle({"id":1,"method":"tools/list"},send)
            tools=send.call_args.args[0]["result"]["tools"]
            self.assertEqual({t["name"] for t in tools if "project_folder" in t["inputSchema"]["properties"]},
                             {"generate_image","fetch_image","edit_reference_image"})
