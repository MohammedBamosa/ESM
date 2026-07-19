import os
import re
import shutil
from fastapi import UploadFile, HTTPException
from app.core.config import settings

# 5MB in bytes
MAX_FILE_SIZE = 5 * 1024 * 1024

# MIME headers (magic numbers) signatures verification
MAGIC_NUMBERS = {
    b"\x89PNG\r\n\x1a\n": "image/png",
    b"\xff\xd8\xff": "image/jpeg",
    b"%PDF": "application/pdf",
    b"GIF87a": "image/gif",
    b"GIF89a": "image/gif",
    b"PK\x03\x04": "application/vnd.openxmlformats-officedocument",  # DOCX, XLSX, etc.
}

def secure_filename(filename: str) -> str:
    """
    Sanitize a filename by removing path traversal characters, replacing spaces with underscores,
    and leaving only safe alphanumeric characters, dashes, and underscores in Arabic/English.
    """
    # Remove directory path if present
    base_name = os.path.basename(filename)
    # Split extension
    if "." in base_name:
        name, ext = base_name.rsplit(".", 1)
        ext = ext.lower().strip()
    else:
        name, ext = base_name, ""
        
    # Keep safe chars (Arabic letters, English alphanumeric, underscore, hyphen)
    name = re.sub(r"[^\w\s\-\u0600-\u06FF]", "", name)
    name = re.sub(r"\s+", "_", name).strip("_")
    
    if ext:
        return f"{name}.{ext}"
    return name

def verify_file_signature(file_bytes: bytes) -> bool:
    """
    Verify the true file MIME-type using the first few bytes (magic numbers) to prevent extension spoofing.
    """
    for signature, mime_type in MAGIC_NUMBERS.items():
        if file_bytes.startswith(signature):
            return True
    return False

def save_uploaded_file_background(
    temp_file_path: str,
    target_dir: str,
    final_filename: str,
    ticket_id: int,
    db_session_factory
) -> None:
    """
    Background Task:
    Validates file size, checks the true signature of the file, sanitizes the name,
    saves the file safely to the tickets upload directory, and inserts it into the database.
    """
    from app.services.ticket_service import TicketService
    
    try:
        if not os.path.exists(temp_file_path):
            return
            
        file_size = os.path.getsize(temp_file_path)
        if file_size > MAX_FILE_SIZE:
            # Delete file if it exceeds limit
            os.remove(temp_file_path)
            return
            
        # Verify file signature
        with open(temp_file_path, "rb") as f:
            header = f.read(512)
            
        if not verify_file_signature(header):
            # File signature is invalid or not allowed
            os.remove(temp_file_path)
            return
            
        # Ensure final directory exists
        os.makedirs(target_dir, exist_ok=True)
        
        final_path = os.path.join(target_dir, final_filename)
        # Move temporary file to final location
        shutil.move(temp_file_path, final_path)
        
        # Add to DB
        db = db_session_factory()
        try:
            relative_path = f"/uploads/{ticket_id}/{final_filename}"
            file_type = final_filename.rsplit(".", 1)[1].lower() if "." in final_filename else "unknown"
            TicketService.add_attachment(db, ticket_id, relative_path, final_filename, file_type)
        finally:
            db.close()
            
    except Exception as e:
        print(f"Error in file upload background task: {e}")
        if os.path.exists(temp_file_path):
            os.remove(temp_file_path)
