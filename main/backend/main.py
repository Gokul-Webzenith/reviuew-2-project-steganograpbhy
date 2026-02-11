import os
import tempfile
import json
import traceback
import base64
from pathlib import Path

from fastapi import FastAPI, APIRouter, UploadFile, File, Form, HTTPException, BackgroundTasks, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
import uvicorn
import zipfile

from crypto_module import CryptoHandler
from stego_module import StegoHandler
from utils import cleanup_temp_files

# --- FastAPI App Initialization ---
app = FastAPI(title="Steganography API", version="10.0.0-final")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"], # For development. Restrict in production.
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition", "X-Stego-Method", "X-Crypto-Method", "X-Generated-Private-Key", "X-Generated-Private-Key-URL"]
)

api_router = APIRouter(prefix="/api")

# --- Singleton Handlers ---
crypto_handler = CryptoHandler()
stego_handler = StegoHandler()
# In-memory store for generated PEMs to avoid filesystem race conditions
generated_pems = {}

def remove_generated_pem(fname: str):
    try:
        if fname in generated_pems:
            del generated_pems[fname]
    except Exception as e:
        print(f"Warning: could not remove generated pem {fname} from memory: {e}")

# --- API Endpoints ---
@api_router.get("/algorithms")
async def get_algorithms():
    """
    Returns all available encryption and steganography algorithms.
    Encryption methods can be combined in any order for multi-level encryption.
    """
    return {
        "encryption": [
            "AES-256",
            "RSA-2048",
            "Blowfish",
            "Salsa20",
            "ChaCha20"
        ],
        "steganography": list(stego_handler.stego_methods.keys())
    }

@api_router.post("/embed")
async def embed_secret(
    request: Request,
    background_tasks: BackgroundTasks,
    cover_file: UploadFile = File(...),
    encryption_method: str = Form(...),
    stego_method: str = Form(...),
    secret_text: str = Form(None),
    secret_file: UploadFile = File(None),
    key_params: str = Form("{}"),
    timestamp: float = Form(None),
    cover_is_video: str = Form(None),
    cover_mime: str = Form(None)
):
    """
    Embed a secret message or file into a cover file using steganography.
    
    Supports multiple encryption methods that will be applied in sequence.
    To use multiple encryption methods, separate them with commas in the encryption_method parameter.
    Example: "AES-256,Blowfish,Salsa20"
    
    The encryption will be applied in the order specified, and decryption must be done in reverse order.
    """
    if not secret_text and not secret_file:
        raise HTTPException(status_code=400, detail="Either secret_text or secret_file must be provided.")
    
    temp_cover_path = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=Path(cover_file.filename).suffix) as temp_cover:
            temp_cover.write(await cover_file.read())
            temp_cover_path = temp_cover.name

        secret_data = secret_text.encode('utf-8') if secret_text else await secret_file.read()
        key_params_dict = json.loads(key_params)
        
        # Parse multiple encryption methods if specified (comma-separated)
        encryption_methods = [m.strip() for m in encryption_method.split(',') if m.strip()]
        if not encryption_methods:
            encryption_methods = ['AES-256']  # Default to AES-256 if no method specified
            
        print(f"[DEBUG] Using encryption chain: {encryption_methods}")
        
        # Apply encryption methods in sequence
        encrypted_data, crypto_meta = crypto_handler.encrypt(secret_data, encryption_methods, key_params_dict)
        
        if secret_file and secret_file.filename:
            crypto_meta["filename"] = secret_file.filename
            
        # Preserve crypto_handler.encrypt() metadata: crypto_meta['encryption_chain'] is a list of dicts
        # containing per-layer params (nonce/tag/salt/etc). Store method names separately for convenience.
        crypto_meta["encryption_methods"] = encryption_methods
        print(f"[DEBUG] crypto_meta after encrypt: {crypto_meta}")
        
        # For backward compatibility, keep the original encryption_method as the last method used
        encryption_method = encryption_methods[-1] if encryption_methods else "AES-256"  # Fix: Added quotes around AES-256

        # Heuristic: enforce video if timestamp provided, filename looks like video, or content-type is video
        is_video_name = Path(cover_file.filename).suffix.lower() in {'.mp4', '.avi', '.mov', '.mkv', '.wmv', '.flv', '.webm', '.3gp', '.mpeg', '.mpg', '.m4v'}
        is_video_mime = (cover_file.content_type or '').startswith('video/')
        # Include frontend hints
        is_video_hint = (cover_is_video or "").lower() == 'true'
        is_video_mime_hint = (cover_mime or "").startswith('video/')
        enforce_video = bool(timestamp) or is_video_name or is_video_mime or is_video_hint or is_video_mime_hint

        # Default timestamp for video inputs if not provided
        if enforce_video and (timestamp is None):
            timestamp = 0.0

        stego_path = stego_handler.embed(
            cover_path=temp_cover_path, ciphertext=encrypted_data,
            stego_method=stego_method, stego_params=key_params_dict,
            crypto_method=encryption_method, crypto_meta=crypto_meta,
            timestamp=timestamp,
            enforce_video=enforce_video
        )
        
        background_tasks.add_task(cleanup_temp_files, [temp_cover_path, stego_path])

        headers = {}
        # If server generated a private key, package it with the stego file into a zip so the client reliably downloads it
        zip_path = None
        if crypto_meta.get("priv_key") and not key_params_dict.get("public_key"):
            try:
                fd_zip, zip_path = tempfile.mkstemp(suffix="_stego_with_key.zip")
                os.close(fd_zip)
                with zipfile.ZipFile(zip_path, 'w') as zf:
                    # add stego file
                    zf.write(stego_path, arcname=os.path.basename(stego_path))
                    # add private key as PEM
                    key_name = f"private_key_{Path(cover_file.filename).stem}.pem"
                    zf.writestr(key_name, crypto_meta["priv_key"])
                # also write a temporary standalone PEM file and provide a URL to fetch it (avoids large headers)
                fd_pem, pem_path = tempfile.mkstemp(suffix=".pem")
                os.close(fd_pem)
                with open(pem_path, 'w', encoding='utf-8') as pf:
                    pf.write(crypto_meta["priv_key"])
                # store a copy in-memory to avoid race with filesystem cleanup
                pem_name = os.path.basename(pem_path)
                generated_pems[pem_name] = crypto_meta["priv_key"]
                # schedule pem cleanup (disk) and in-memory removal
                background_tasks.add_task(cleanup_temp_files, [pem_path])
                background_tasks.add_task(remove_generated_pem, pem_name)
                # expose URL for client to download the PEM (absolute URL for reliability)
                headers["X-Generated-Private-Key-URL"] = f"{str(request.base_url).rstrip('/')}/api/generated_key/{pem_name}"
                # schedule cleanup of the zip as well
                background_tasks.add_task(cleanup_temp_files, [zip_path])
                # set response to send the zip instead
                stego_path = zip_path
                headers["X-Generated-Private-Key"] = base64.b64encode(crypto_meta["priv_key"].encode("utf-8")).decode("utf-8")
            except Exception:
                # fallback: still set header if zip creation fails
                headers["X-Generated-Private-Key"] = base64.b64encode(crypto_meta["priv_key"].encode("utf-8")).decode("utf-8")

        # Determine correct media type and filename based on actual output
        out_suffix = Path(stego_path).suffix.lower()
        if out_suffix in {'.zip'}:
            media_type = 'application/zip'
            out_name = f"stego_{Path(cover_file.filename).stem}.zip"
        elif out_suffix in {'.mp4', '.avi', '.mov', '.mkv', '.wmv', '.flv', '.webm'}:
            media_type = "video/mp4" if out_suffix == '.mp4' else "video/x-msvideo" if out_suffix == '.avi' else "video/octet-stream"
            out_name = f"stego_{Path(cover_file.filename).stem}{out_suffix}"
        else:
            media_type = "image/png"
            out_name = f"stego_{Path(cover_file.filename).stem}.png"
        
        print(f"[DEBUG] /api/embed headers: {headers}")
        print(f"[DEBUG] /api/embed returning: media_type={media_type}, filename={out_name}, actual_path={stego_path}")
        print(f"[DEBUG] /api/embed crypto_meta keys: {list(crypto_meta.keys())}, headers prepared: {headers}")

        return FileResponse(
            stego_path,
            media_type=media_type,
            filename=out_name,
            background=background_tasks,
            headers=headers
        )
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Embedding failed: {str(e)}")
    finally:
        cleanup_temp_files([temp_cover_path])

@api_router.post("/extract")
async def extract_secret(
    background_tasks: BackgroundTasks,
    stego_file: UploadFile = File(...),
    key_params: str = Form("{}"),
    timestamp: float = Form(None)
):
    temp_stego_path = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=Path(stego_file.filename).suffix) as tmp_file:
            contents = await stego_file.read()
            tmp_file.write(contents)
            temp_stego_path = tmp_file.name
        
        background_tasks.add_task(cleanup_temp_files, [temp_stego_path])
        key_params_dict = json.loads(key_params)
        
        # If this appears to be a video and timestamp wasn't provided, default to 0.0
        is_video_name = Path(stego_file.filename).suffix.lower() in {'.mp4', '.avi', '.mov', '.mkv', '.wmv', '.flv', '.webm', '.3gp', '.mpeg', '.mpg', '.m4v'}
        is_video_mime = (stego_file.content_type or '').startswith('video/')
        if (timestamp is None) and (is_video_name or is_video_mime):
            timestamp = 0.0

        encrypted_bytes, header_meta = stego_handler.extract(
            stego_path=temp_stego_path, 
            params=key_params_dict, 
            timestamp=timestamp
        )
        
        encryption_method = header_meta.get('crypto_method')
        
        crypto_meta = header_meta.get("crypto_meta", {})
        
        try:
            # Get the encryption chain from metadata or use the legacy single method
            encryption_chain = crypto_meta.get("encryption_chain")
            if not encryption_chain:
                # Legacy support for single encryption method
                encryption_chain = [header_meta['crypto_method']]
            
            print(f"[DEBUG] Using decryption chain: {encryption_chain}")
            
            # Decrypt using the crypto handler which will handle the chain in reverse order
            decrypted_data = crypto_handler.decrypt(encrypted_bytes, key_params_dict, crypto_meta)

        except ValueError as dec_err:
            # Common cause: wrong key/password or corrupted payload
            msg = str(dec_err)

            # Stream cipher auth failures (Salsa20/ChaCha20 HMAC) should be a clean 400
            if (
                'Authentication failed for Salsa20' in msg
                or 'Authentication failed for ChaCha20' in msg
                or 'Missing authentication tag for Salsa20' in msg
                or 'Missing authentication tag for ChaCha20' in msg
            ):
                raise HTTPException(status_code=400, detail=(
                    "Decryption failed: wrong password/key (authentication failed). "
                    "Please enter the same password/key used during embedding."
                ))

            if 'Incorrect decryption' in msg or 'Invalid aes_key_len' in msg or 'Missing aes_key_len' in msg:
                raise HTTPException(status_code=400, detail=(
                    "Decryption failed. Likely causes: "
                    "1. The provided private key does not match the public key used when embedding, or\n"
                    "2. The stego payload was corrupted/modified, or\n"
                    "3. The decryption keys/parameters don't match the encryption chain.\n\n"
                    "Please verify:\n"
                    "- You are using the correct private key that pairs with the public key used during embedding\n"
                    "- You are providing all required keys/passwords in the correct order\n"
                    "You can also call /api/extract/header to inspect the embedded header metadata."
                ))
            raise

        try:
            content = decrypted_data.decode('utf-8')
            return JSONResponse(content={
                "type": "text", "content": content,
                "stego_method": header_meta['stego_method'], "crypto_method": encryption_method
            })
        except UnicodeDecodeError:
            output_filename = crypto_meta.get("filename", "extracted_secret.bin")
            headers = {
                "Content-Disposition": f"attachment; filename=\"{output_filename}\"",
                "X-Stego-Method": header_meta['stego_method'],
                "X-Crypto-Method": encryption_method
            }
            return Response(content=decrypted_data, media_type="application/octet-stream", headers=headers)
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Extraction failed: {str(e)}")


@api_router.post("/extract/header")
async def extract_header(
    stego_file: UploadFile = File(...),
    timestamp: float = Form(None)
):
    """Return only the embedded header metadata without attempting to decrypt the payload.
    Useful to inspect which crypto method and metadata were embedded (including aes_key_len, pub_key, filename).
    """
    temp_stego_path = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=Path(stego_file.filename).suffix) as tmp_file:
            contents = await stego_file.read()
            tmp_file.write(contents)
            temp_stego_path = tmp_file.name

        key_params_dict = {}
        # Determine video by extension if timestamp omitted
        is_video_name = Path(stego_file.filename).suffix.lower() in {'.mp4', '.avi', '.mov', '.mkv', '.wmv', '.flv', '.webm', '.3gp', '.mpeg', '.mpg', '.m4v'}
        is_video_mime = (stego_file.content_type or '').startswith('video/')
        if (timestamp is None) and (is_video_name or is_video_mime):
            timestamp = 0.0

        _, header_meta = stego_handler.extract(stego_path=temp_stego_path, params=key_params_dict, timestamp=timestamp)
        # Sanitize header for JSON serializability
        return JSONResponse(content=header_meta)
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Header extraction failed: {str(e)}")
    finally:
        cleanup_temp_files([temp_stego_path])


@api_router.post("/embed/video")
async def embed_secret_video(
    request: Request,
    background_tasks: BackgroundTasks,
    cover_file: UploadFile = File(...),
    encryption_method: str = Form(...),
    stego_method: str = Form(...),
    secret_text: str = Form(None),
    secret_file: UploadFile = File(None),
    key_params: str = Form("{}"),
    stego_params: str = Form("{}"),
    timestamp: float = Form(None)
):
    print(f"[DEBUG] /api/embed/video called: cover_file={cover_file.filename}, timestamp={timestamp}")
    if not secret_text and not secret_file:
        raise HTTPException(status_code=400, detail="Either secret_text or secret_file must be provided.")

    temp_cover_path = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=Path(cover_file.filename).suffix) as temp_cover:
            temp_cover.write(await cover_file.read())
            temp_cover_path = temp_cover.name
        
        secret_data = secret_text.encode('utf-8') if secret_text else await secret_file.read()
        key_params_dict = json.loads(key_params)
        
        # Parse multiple encryption methods if specified (comma-separated)
        encryption_methods = [m.strip() for m in encryption_method.split(',') if m.strip()]
        if not encryption_methods:
            encryption_methods = ['AES-256']  # Default to AES-256 if no method specified
            
        print(f"[DEBUG] Using encryption chain (video): {encryption_methods}")
        
        # Apply encryption methods in sequence
        encrypted_data, crypto_meta = crypto_handler.encrypt(secret_data, encryption_methods, key_params_dict)
        
        if secret_file and secret_file.filename:
            crypto_meta["filename"] = secret_file.filename
            
        # Preserve crypto_handler.encrypt() metadata (per-layer params). Store method names separately.
        crypto_meta["encryption_methods"] = encryption_methods
        print(f"[DEBUG] crypto_meta after encrypt (video): {crypto_meta}")
        
        # For backward compatibility, keep the original encryption_method as the last method used
        encryption_method = encryption_methods[-1] if encryption_methods else 'AES-256'
        
        # Always enforce video; default timestamp if missing
        if timestamp is None:
            timestamp = 0.0

        stego_path = stego_handler.embed(
            cover_path=temp_cover_path, ciphertext=encrypted_data,
            stego_method=stego_method, stego_params=key_params_dict,
            crypto_method=encryption_method, crypto_meta=crypto_meta,
            timestamp=timestamp,
            enforce_video=True
        )

        background_tasks.add_task(cleanup_temp_files, [temp_cover_path, stego_path])

        headers = {}
        zip_path = None
        if crypto_meta.get("priv_key"):
            try:
                fd_zip, zip_path = tempfile.mkstemp(suffix="_stego_with_key.zip")
                os.close(fd_zip)
                with zipfile.ZipFile(zip_path, 'w') as zf:
                    zf.write(stego_path, arcname=os.path.basename(stego_path))
                    key_name = f"private_key_{Path(cover_file.filename).stem}.pem"
                    zf.writestr(key_name, crypto_meta["priv_key"])
                # also write a temporary standalone PEM file and provide a URL to fetch it
                fd_pem, pem_path = tempfile.mkstemp(suffix=".pem")
                os.close(fd_pem)
                with open(pem_path, 'w', encoding='utf-8') as pf:
                    pf.write(crypto_meta["priv_key"])
                pem_name = os.path.basename(pem_path)
                generated_pems[pem_name] = crypto_meta["priv_key"]
                background_tasks.add_task(cleanup_temp_files, [zip_path, pem_path])
                background_tasks.add_task(remove_generated_pem, pem_name)
                stego_path = zip_path
                headers["X-Generated-Private-Key"] = base64.b64encode(crypto_meta["priv_key"].encode("utf-8")).decode("utf-8")
                headers["X-Generated-Private-Key-URL"] = f"{str(request.base_url).rstrip('/')}/api/generated_key/{pem_name}"
            except Exception:
                headers["X-Generated-Private-Key"] = base64.b64encode(crypto_meta["priv_key"].encode("utf-8")).decode("utf-8")

        # Force video response typing - use actual output extension
        out_suffix = Path(stego_path).suffix.lower()
        if out_suffix in {'.mp4', '.avi', '.mov', '.mkv', '.wmv', '.flv', '.webm'}:
            media_type = "video/mp4" if out_suffix == '.mp4' else "video/x-msvideo" if out_suffix == '.avi' else "video/octet-stream"
            out_name = f"stego_{Path(cover_file.filename).stem}{out_suffix}"
        else:
            # Fallback to .avi if no recognized extension
            media_type = "video/x-msvideo"
            out_name = f"stego_{Path(cover_file.filename).stem}.avi"
        
        print(f"[DEBUG] /api/embed/video headers: {headers}")
        print(f"[DEBUG] Returning video: media_type={media_type}, filename={out_name}, actual_path={stego_path}")
        print(f"[DEBUG] /api/embed/video crypto_meta keys: {list(crypto_meta.keys())}, headers prepared: {headers}")

        return FileResponse(
            stego_path,
            media_type=media_type,
            filename=out_name,
            background=background_tasks,
            headers=headers
        )
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Video embedding failed: {str(e)}")
    finally:
        cleanup_temp_files([temp_cover_path])

@api_router.post("/embed/audio")
async def embed_secret_audio(
    request: Request,
    background_tasks: BackgroundTasks,
    cover_file: UploadFile = File(...),
    encryption_method: str = Form(...),
    stego_method: str = Form(...),
    secret_text: str = Form(None),
    secret_file: UploadFile = File(None),
    key_params: str = Form("{}"),
    timestamp: float = Form(None),
    cover_is_audio: str = Form(None),
    cover_mime: str = Form(None)
):
    print(f"[DEBUG] /api/embed/audio called: cover_file={cover_file.filename}")
    if not secret_text and not secret_file:
        raise HTTPException(status_code=400, detail="Either secret_text or secret_file must be provided.")

    temp_cover_path = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=Path(cover_file.filename).suffix) as temp_cover:
            temp_cover.write(await cover_file.read())
            temp_cover_path = temp_cover.name

        secret_data = secret_text.encode('utf-8') if secret_text else await secret_file.read()
        key_params_dict = json.loads(key_params)
        
        # Parse multiple encryption methods if specified (comma-separated)
        encryption_methods = [m.strip() for m in encryption_method.split(',') if m.strip()]
        if not encryption_methods:
            encryption_methods = ['AES-256']  # Default to AES-256 if no method specified
            
        print(f"[DEBUG] Using encryption chain (audio): {encryption_methods}")
        
        # Apply encryption methods in sequence
        encrypted_data, crypto_meta = crypto_handler.encrypt(secret_data, encryption_methods, key_params_dict)
        
        if secret_file and secret_file.filename:
            crypto_meta["filename"] = secret_file.filename
            
        # Preserve crypto_handler.encrypt() metadata (per-layer params). Store method names separately.
        crypto_meta["encryption_methods"] = encryption_methods
        print(f"[DEBUG] crypto_meta after encrypt (audio): {crypto_meta}")
        
        # For backward compatibility, keep the original encryption_method as the last method used
        encryption_method = encryption_methods[-1] if encryption_methods else 'AES-256'

        # Call generic embed; StegoHandler will detect audio and handle accordingly
        stego_path = stego_handler.embed(
            cover_path=temp_cover_path, 
            ciphertext=encrypted_data,
            stego_method=stego_method, 
            stego_params=key_params_dict,
            crypto_method=encryption_method, 
            crypto_meta=crypto_meta,
            timestamp=timestamp,
            enforce_video=False
        )

        background_tasks.add_task(cleanup_temp_files, [temp_cover_path, stego_path])

        headers = {}
        zip_path = None
        if crypto_meta.get("priv_key") and not key_params_dict.get("public_key"):
            try:
                fd_zip, zip_path = tempfile.mkstemp(suffix="_stego_with_key.zip")
                os.close(fd_zip)
                with zipfile.ZipFile(zip_path, 'w') as zf:
                    zf.write(stego_path, arcname=os.path.basename(stego_path))
                    key_name = f"private_key_{Path(cover_file.filename).stem}.pem"
                    zf.writestr(key_name, crypto_meta["priv_key"])
                # create standalone PEM
                fd_pem, pem_path = tempfile.mkstemp(suffix=".pem")
                os.close(fd_pem)
                with open(pem_path, 'w', encoding='utf-8') as pf:
                    pf.write(crypto_meta["priv_key"])
                pem_name = os.path.basename(pem_path)
                generated_pems[pem_name] = crypto_meta["priv_key"]
                # schedule cleanup
                background_tasks.add_task(cleanup_temp_files, [zip_path, pem_path])
                background_tasks.add_task(remove_generated_pem, pem_name)
                stego_path = zip_path
                headers["X-Generated-Private-Key"] = base64.b64encode(crypto_meta["priv_key"].encode("utf-8")).decode("utf-8")
                headers["X-Generated-Private-Key-URL"] = f"{str(request.base_url).rstrip('/')}/api/generated_key/{pem_name}"
            except Exception:
                headers["X-Generated-Private-Key"] = base64.b64encode(crypto_meta["priv_key"].encode("utf-8")).decode("utf-8")

        out_suffix = Path(stego_path).suffix.lower()
        if out_suffix in {'.zip'}:
            media_type = 'application/zip'
            out_name = f"stego_{Path(cover_file.filename).stem}.zip"
        elif out_suffix in {'.mp3'}:
            media_type = 'audio/mpeg'
            out_name = f"stego_{Path(cover_file.filename).stem}{out_suffix}"
        elif out_suffix in {'.wav'}:
            media_type = 'audio/wav'
            out_name = f"stego_{Path(cover_file.filename).stem}{out_suffix}"
        else:
            # fallback to octet-stream
            media_type = 'application/octet-stream'
            out_name = f"stego_{Path(cover_file.filename).stem}{out_suffix or '.wav'}"

        print(f"[DEBUG] /api/embed/audio headers: {headers}")
        print(f"[DEBUG] /api/embed/audio returning: media_type={media_type}, filename={out_name}, actual_path={stego_path}")
        print(f"[DEBUG] /api/embed/audio crypto_meta keys: {list(crypto_meta.keys())}, headers prepared: {headers}")

        return FileResponse(
            stego_path,
            media_type=media_type,
            filename=out_name,
            background=background_tasks,
            headers=headers
        )
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Audio embedding failed: {str(e)}")
    finally:
        cleanup_temp_files([temp_cover_path])

@api_router.post("/embed/textfile")
async def embed_secret_textfile(
    request: Request,
    background_tasks: BackgroundTasks,
    cover_file: UploadFile = File(...),
    encryption_method: str = Form(...),
    stego_method: str = Form(...),
    secret_text: str = Form(None),
    secret_file: UploadFile = File(None),
    key_params: str = Form("{}"),
    timestamp: float = Form(None),
    cover_is_audio: str = Form(None),
    cover_mime: str = Form(None)
):
    """Embed and return a JSON containing the stego file as base64 and the generated private key text (if any).
    This endpoint is a convenience for environments where automatic file downloads fail.
    """
    if not secret_text and not secret_file:
        raise HTTPException(status_code=400, detail="Either secret_text or secret_file must be provided.")

    temp_cover_path = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=Path(cover_file.filename).suffix) as temp_cover:
            temp_cover.write(await cover_file.read())
            temp_cover_path = temp_cover.name

        secret_data = secret_text.encode('utf-8') if secret_text else await secret_file.read()
        key_params_dict = json.loads(key_params)
        
        # Parse multiple encryption methods if specified (comma-separated)
        encryption_methods = [m.strip() for m in encryption_method.split(',') if m.strip()]
        if not encryption_methods:
            encryption_methods = ['AES-256']  # Default to AES-256 if no method specified
            
        print(f"[DEBUG] Using encryption chain (textfile): {encryption_methods}")
        
        # Apply encryption methods in sequence
        encrypted_data, crypto_meta = crypto_handler.encrypt(secret_data, encryption_methods, key_params_dict)
        
        if secret_file and secret_file.filename:
            crypto_meta["filename"] = secret_file.filename
            
        # Preserve crypto_handler.encrypt() metadata (per-layer params). Store method names separately.
        crypto_meta["encryption_methods"] = encryption_methods
        print(f"[DEBUG] crypto_meta after encrypt (textfile): {crypto_meta}")
        
        # For backward compatibility, keep the original encryption_method as the last method used
        encryption_method = encryption_methods[-1] if encryption_methods else 'AES-256'

        # Call generic embed; StegoHandler will handle the appropriate embedding
        stego_path = stego_handler.embed(
            cover_path=temp_cover_path,
            ciphertext=encrypted_data,
            stego_method=stego_method,
            stego_params=key_params_dict,
            crypto_method=encryption_method,
            crypto_meta=crypto_meta,
            timestamp=timestamp,
            enforce_video=False
        )

        # Read final stego bytes
        with open(stego_path, 'rb') as sf:
            stego_bytes = sf.read()

        # Schedule cleanup
        background_tasks.add_task(cleanup_temp_files, [temp_cover_path, stego_path])

        # Prepare response JSON: base64 of stego file + optional private key text
        stego_b64 = base64.b64encode(stego_bytes).decode('utf-8')
        priv_key_text = None
        if crypto_meta.get('priv_key') and not key_params_dict.get('public_key'):
            priv_key_text = crypto_meta.get('priv_key')

        # Also store a copy in the in-memory map so the generated_key getter can still serve it
        if priv_key_text:
            pem_name = f"generated_inline_{int(Path(stego_path).stat().st_mtime)}.pem"
            generated_pems[pem_name] = priv_key_text
            # Remove after short delay
            background_tasks.add_task(remove_generated_pem, pem_name)

        return JSONResponse(content={
            'filename': f"stego_{Path(cover_file.filename).stem}{Path(stego_path).suffix}",
            'stego_b64': stego_b64,
            'private_key': priv_key_text,
            'encryption_chain': crypto_meta.get('encryption_methods', [encryption_method])
        })
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Text file embedding failed: {str(e)}")
    finally:
        cleanup_temp_files([temp_cover_path])
@app.get("/")
async def root():
    return {"message": "Steganography System API is running."}


@api_router.get('/generated_key/{fname}')
async def get_generated_key(fname: str):
    # Serve temporary generated PEM files created during embedding
    # Prefer in-memory copy (more reliable) then fall back to filesystem
    if fname in generated_pems:
        content = generated_pems[fname]
        return Response(content=content, media_type='application/x-pem-file', headers={"Content-Disposition": f"attachment; filename=\"{fname}\""})
    temp_dir_files = [f for f in Path(tempfile.gettempdir()).iterdir() if f.name == fname]
    if temp_dir_files:
        file_path = str(temp_dir_files[0])
        return FileResponse(file_path, media_type='application/x-pem-file', filename=fname)
    raise HTTPException(status_code=404, detail='Generated key not found or expired.')

app.include_router(api_router)

if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)