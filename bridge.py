"""Forward local MCP to the SSH-hosted connector; upload explicit local references."""
import json
import os
import subprocess
import sys
import threading
import pathlib
import base64
import uuid
import tempfile
import stat
import time
from server import dispatch, reference_data_url, request_paths, saved_images, output_root, client_root, validate_png, atomic_json

def prepare(message):
    if message.get('method') == 'tools/call':
        params = message.get('params') or {}
        if params.get('name') in ('generate_image', 'edit_reference_image'):
            args = params.get('arguments') or {}
            if args.get('reference_ticket') is not None:
                ticket = args['reference_ticket']
                if isinstance(ticket, str) and ticket.count(':') == 1:
                    sid, rid = ticket.split(':')
                    try:
                        folder, rid = request_paths({'session_id':sid,'request_id':rid})
                    except ValueError:
                        folder = None
                    if folder is not None and (folder / (rid + '.png')).is_file():
                        if args.get('reference_image') is not None:
                            raise ValueError('Choose one reference.')
                        args['reference_image'] = reference_data_url(str(folder / (rid + '.png')))
                        del args['reference_ticket']
            elif args.get('reference_image') is not None:
                reference = args['reference_image']
                if isinstance(reference, str) and not reference.startswith('data:'):
                    path = pathlib.Path(reference).expanduser().resolve()
                    if any(root in path.parents for root in (output_root()/'clients', output_root()/'sessions')):
                        raise ValueError('Use the exact reference_ticket for a saved generated image in this chat.')
                args['reference_image'] = reference_data_url(reference)
    return message

def local_result(message):
    params = message.get('params') or {}
    if message.get('method') != 'tools/call':
        return None
    args = params.get('arguments') or {}
    if params.get('name') == 'fetch_image':
        ticket = args.get('ticket')
        if set(args) != {'ticket'} or not isinstance(ticket, str) or ticket.count(':') != 1:
            return None
        sid, rid = ticket.split(':')
        keys = {'session_id':sid,'request_id':rid}
    elif params.get('name') == 'recover_saved_image':
        aliases = {'sessionId':'session_id','requestId':'request_id','Session id':'session_id','Request id':'request_id'}
        keys = {aliases.get(k,k):v for k,v in args.items()}
        if set(keys) != {'session_id','request_id'} or len(keys) != len(args):
            return None
    else:
        return None
    try:
        folder, rid = request_paths(keys)
    except ValueError:
        return None
    if ((folder/(rid+'.json')).is_file() and (folder/(rid+'.png')).is_file()) or (folder/(rid+'.state.json')).is_file():
        return saved_images(keys)
    return None


def cache_result(line):
    message = json.loads(line)
    result = message.get('result') or {}
    content = result.get('content', []) if isinstance(result, dict) else []
    images = [block for block in content if block.get('type') == 'image']
    texts = [block for block in content if block.get('type') == 'text']
    if not images or not texts:
        return line
    info = json.loads(texts[0]['text'])
    sid, rid = info['session_id'], info['request_id']
    if any(not isinstance(value, str) or str(uuid.UUID(value)) != value for value in (sid,rid)):
        raise ValueError('Remote image identifiers are invalid.')
    folder = client_root() / 'sessions' / sid
    if folder.resolve() != folder:
        raise ValueError('Invalid local image cache path.')
    folder.mkdir(parents=True, mode=0o700, exist_ok=True)
    path = folder / (rid + '.png')
    meta = folder / (rid + '.json')
    if any(p.is_symlink() for p in (path, meta, folder/'.session')):
        raise ValueError('Invalid local cache file.')
    data = base64.b64decode(images[0]['data'], validate=True)
    if len(data) > 32 * 1024 * 1024:
        raise ValueError('Remote image is too large to cache.')
    validate_png(data)
    if path.exists() and path.read_bytes() != data:
        raise ValueError('Local image ticket collision.')
    if not path.exists():
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(dir=folder, delete=False) as output:
                temporary = pathlib.Path(output.name)
                output.write(data)
            try:
                os.link(temporary, path)
            except FileExistsError:
                if path.read_bytes() != data:
                    raise ValueError('Local image ticket collision.')
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
    (folder/'.session').write_text(sid)
    info['remote_path'] = info['path']
    info['path'] = str(path)
    atomic_json(meta, info)
    texts[0]['text'] = json.dumps(info)
    return json.dumps(message) + '\n'


def remote_call(message, send, project=None):
    client = os.environ.get('OMNIROUTE_IMAGE_CLIENT')
    if client not in ('claude-desktop', 'claude-code', 'opencode'):
        raise ValueError('An explicit client name is required.')
    host = os.environ.get('OMNIROUTE_IMAGE_SSH_HOST')
    if not host:
        raise ValueError('Set OMNIROUTE_IMAGE_SSH_HOST in image.env to your worker SSH alias.')
    command = 'set -eu; . "$HOME/services/image-mcp/image.env"; export OMNIROUTE_IMAGE_CLIENT=' + client + '; exec python3 "$HOME/services/image-mcp/server.py"'
    process = subprocess.Popen(
        ['/usr/bin/ssh','-C','-T','-o','BatchMode=yes','-o','ConnectTimeout=10',
         '-o','ServerAliveInterval=30','-o','ServerAliveCountMax=3',
         host, command],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    ticket = None
    expired = threading.Event()
    def expire():
        expired.set()
        try:
            process.kill()
        except ProcessLookupError:
            pass
    deadline = threading.Timer(50, expire)
    deadline.daemon = True
    deadline.start()

    def exchange(request):
        process.stdin.write(json.dumps(request)+'\n')
        process.stdin.flush()
        for line in process.stdout:
            response = json.loads(line)
            if response.get('id') == request['id']:
                return response
            if 'id' not in response:
                send(response)
        raise RuntimeError('SSH connection ended before the result arrived.')

    try:
        message = json.loads(json.dumps(message))
        params = message.get('params') or {}
        if params.get('name') in ('generate_image', 'edit_reference_image'):
            args = params.get('arguments') or {}
            if 'session_id' not in args and 'request_id' not in args:
                if not args.get('reference_ticket'):
                    setup = exchange({'jsonrpc':'2.0','id':'setup-'+str(uuid.uuid4()),
                        'method':'tools/call','params':{'name':'create_image_session','arguments':{}}})
                    result = setup.get('result') or {}
                    if 'error' in setup or result.get('isError'):
                        raise RuntimeError('Could not prepare a remote image session. No image was submitted.')
                    identifiers = json.loads(result['content'][0]['text'])
                    args['session_id'] = identifiers['session_id']
                    args['request_id'] = identifiers['request_id']
                elif isinstance(args['reference_ticket'], str) and args['reference_ticket'].count(':') == 1:
                    args['session_id'] = args['reference_ticket'].split(':')[0]
                    args['request_id'] = str(uuid.uuid4())
                params['arguments'] = args
            if args.get('session_id') and 'request_id' not in args:
                args['request_id'] = str(uuid.uuid4())
                params['arguments'] = args
            if args.get('session_id') and args.get('request_id'):
                if project:
                    bind_project(args['session_id'], args['request_id'], project)
                ticket = args['session_id'] + ':' + args['request_id']
        return exchange(message)
    except (OSError, ValueError, RuntimeError, KeyError, TypeError) as exc:
        detail = ('Hosted image connection failed. No automatic retry was made. '
                  'If an image was submitted it may still be running or billed. ')
        if expired.is_set():
            detail = 'Connection reached its 50-second limit. ' + detail
        if ticket:
            detail += 'Recover only this exact ticket with fetch_image: ' + ticket
        else:
            detail += 'Check the server connection before your next request.'
        raise RuntimeError(detail) from exc
    finally:
        deadline.cancel()
        try:
            process.stdin.close()
        except (OSError, BrokenPipeError):
            pass
        process.stdout.close()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def export_folder(project=None):
    configured = os.environ.get("OMNIROUTE_IMAGE_EXPORT_DIR")
    if not configured:
        if project is not None:
            raise ValueError("Configure OMNIROUTE_IMAGE_EXPORT_DIR to save a project output.")
        return None
    root = pathlib.Path(configured).expanduser()
    if not root.is_absolute() or root.is_symlink():
        raise ValueError("Choose an absolute export directory on this Mac.")
    if project is None:
        return root
    if (not isinstance(project, str) or not project.strip() or project.startswith(".")
            or pathlib.Path(project).name != project or len(project.encode()) > 180):
        raise ValueError("Use a single project folder name inside the output directory.")
    dest = root / project
    if dest.is_symlink():
        raise ValueError("The project folder must be inside the output directory.")
    return dest


def bind_project(sid, rid, project):
    if any(str(uuid.UUID(k)) != k for k in (sid, rid)):
        raise ValueError("Invalid image ticket.")
    session = client_root() / "export-folders" / sid
    if session.resolve() != session:
        raise ValueError("Invalid cache directory.")
    session.mkdir(mode=0o700, parents=True, exist_ok=True)
    marker = session / (rid + ".export.json")
    # Bind a ticket to one destination. A simultaneous fetch sees a complete marker.
    with tempfile.NamedTemporaryFile(dir=session, mode="w+") as tmp:
        json.dump(project, tmp)
        tmp.flush()
        try:
            os.link(tmp.name, marker)
        except FileExistsError:
            if marker.is_symlink():
                raise ValueError("Invalid export record.")
            saved_project = json.loads(marker.read_text())
            if project and project != saved_project:
                raise ValueError("This ticket already has an output destination.")
            project = saved_project
    return project


def export_result(result, dest):
    if dest is None or result.get("isError"):
        return
    blocks = result.get("content", [])
    text = next((b for b in blocks if b.get("type") == "text"), None)
    if not text:
        return
    try:
        info = json.loads(text["text"])
        if not isinstance(info, dict):
            return
        if "ticket" in info:
            sid, rid = info["ticket"].split(":")
        elif info.get("session_id") and info.get("request_id"):
            sid, rid = info["session_id"], info["request_id"]
        else:
            return
        if any(str(uuid.UUID(k)) != k for k in (sid, rid)):
            raise ValueError("Invalid image ticket.")
        image = next((b for b in blocks if b.get("type") == "image"), None)
        root = export_folder()
        project = "" if dest == root else dest.name
        if image is None and not project:
            return
        project = bind_project(sid, rid, project)
        if image is None:
            return
        dest = export_folder(project or None)
        data = base64.b64decode(image["data"], validate=True)
        if len(data) > 32 * 1024 * 1024:
            raise ValueError("Image exceeds the export limit.")
        validate_png(data)
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        flags = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY
        directory = os.open(root, flags)
        try:
            if project:
                try:
                    os.mkdir(project, 0o700, dir_fd=directory)
                except FileExistsError:
                    pass
                child = os.open(project, flags, dir_fd=directory)
                os.close(directory)
                directory = child
            filename = sid + "_" + rid + ".png"
            temporary = ".export-" + str(uuid.uuid4())
            fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=directory)
            try:
                with os.fdopen(fd, "wb") as output:
                    output.write(data)
                try:
                    os.link(temporary, filename, src_dir_fd=directory, dst_dir_fd=directory)
                except FileExistsError:
                    with os.fdopen(os.open(filename, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                                           dir_fd=directory), "rb") as existing:
                        if (not stat.S_ISREG(os.fstat(existing.fileno()).st_mode)
                                or existing.read(len(data) + 1) != data):
                            raise ValueError("A different file already uses this output name.")
            finally:
                os.unlink(temporary, dir_fd=directory)
        finally:
            os.close(directory)
        info["output_path"] = str(dest / filename)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        blocks.append({"type":"text","text":"Export unavailable: " + str(exc)})
        return
    text["text"] = json.dumps(info)


def handle(message, send):
    try:
        if message.get('method') != 'tools/call':
            result = dispatch(message)
            if message.get("method") == "tools/list" and os.environ.get("OMNIROUTE_IMAGE_EXPORT_DIR"):
                for tool in result["tools"]:
                    if tool["name"] in ("generate_image", "edit_reference_image", "fetch_image"):
                        tool["inputSchema"]["properties"]["project_folder"] = {
                            "type": "string", "description": "Project folder name inside the default Mac output directory. Supply it when this project has a target folder. Omit for a loose output."
                        }
                    if tool["name"] in ("generate_image", "edit_reference_image"):
                        tool["description"] += " For project deliverables supply project_folder on this call so the ticket remembers the destination."
            if message.get('method') == 'initialize':
                result['serverInfo']['version'] += '-ssh-on-demand'
            send({'jsonrpc':'2.0','id':message['id'],'result':result})
            return
        params = message.get("params") or {}
        args = dict(params.get("arguments") or {})
        project = args.pop("project_folder", None) if params.get("name") in ("generate_image", "edit_reference_image", "fetch_image") else None
        dest = export_folder(project)
        message = dict(message, params=dict(params, arguments=args))
        if params.get('name') == 'upload_image_to_figma':
            # The Mac holds the cached PNG; the worker may have no route to Figma.
            send({'jsonrpc':'2.0','id':message['id'],'result':dispatch(message)})
            return
        local = local_result(message)
        if local is not None:
            export_result(local, dest)
            send({'jsonrpc':'2.0','id':message['id'],'result':local})
            return
        response = remote_call(prepare(message), send, project)
        try:
            response = json.loads(cache_result(json.dumps(response)))
        except (ValueError, KeyError, OSError, TypeError):
            print('Image returned; local cache unavailable. Use its ticket to fetch again.', file=sys.stderr)
        if "result" in response:
            export_result(response["result"], dest)
        send(response)
    except Exception as exc:
        send({'jsonrpc':'2.0','id':message.get('id'),'result':{'isError':True,
            'content':[{'type':'text','text':str(exc)}]}})


def hosted_copy(path):
    """True for files the bridge cache writes; local-mode job files and metadata mean an original."""
    if path.name.endswith(('.state.json', '.job.json', '.reserved', '.active')):
        return False
    if path.name.endswith('.json'):
        return 'remote_path' in json.loads(path.read_text())
    return True


def prune_cache(days=30):
    """Trash this client's cached hosted sessions untouched for `days`; the SSH worker keeps the originals."""
    try:
        cutoff = time.time() - days * 86400
        for folder in (client_root() / 'sessions').iterdir():
            if not folder.is_dir() or folder.is_symlink():
                continue
            files = list(folder.iterdir())
            if max(p.lstat().st_mtime for p in (folder, *files)) < cutoff and all(map(hosted_copy, files)):
                subprocess.run(['/usr/bin/trash', str(folder)], check=False, capture_output=True)
    except (OSError, ValueError):
        pass


def main():
    prune_cache()  # before serving, so a fetch never races a folder being trashed
    lock = threading.Lock()
    def send(message):
        with lock:
            sys.stdout.write(json.dumps(message)+'\n')
            sys.stdout.flush()
    for line in sys.stdin:
        try:
            message = json.loads(line)
            if not isinstance(message, dict):
                raise ValueError('Expected a JSON-RPC object.')
        except (ValueError, TypeError):
            send({'jsonrpc':'2.0','id':None,'error':{'code':-32700,'message':'Invalid JSON-RPC message'}})
            continue
        if 'id' not in message:
            continue
        if message.get('method') == 'tools/call':
            threading.Thread(target=handle, args=(message,send), daemon=True).start()
        else:
            handle(message,send)


if __name__ == '__main__':
    main()
