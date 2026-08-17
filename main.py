import os
import io
import uuid
import shutil
import secrets
from typing import Optional
from fastapi import FastAPI, Depends, Form, File, UploadFile, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

import models
from database import engine, get_db, Base
from auth import hash_password, verify_password, sign_session, verify_session, get_current_admin, NeedLoginException
import qrcode

# Create required directories on start
os.makedirs("static/uploads/products", exist_ok=True)
os.makedirs("static/uploads/shop", exist_ok=True)

# Initialize FastAPI App
app = FastAPI(title="QR Catalog Project")

# Mount Static Files
app.mount("/static", StaticFiles(directory="static"), name="static")

# Setup Jinja2 Templates
templates = Jinja2Templates(directory="templates")

# Custom uppercase template filter
def uppercase_filter(s: str) -> str:
    return s.upper() if s else ""
templates.env.filters["uppercase"] = uppercase_filter

# Global Exception Handler for Redirecting back to Login
@app.exception_handler(NeedLoginException)
async def login_redirect_exception_handler(request: Request, exc: NeedLoginException):
    return RedirectResponse(url="/login", status_code=303)

# Startup DB Initialization and Seed Data
@app.on_event("startup")
def startup_event():
    # Create database tables
    Base.metadata.create_all(bind=engine)
    
    db = next(get_db())
    try:
        # Check and populate default administrator
        admin = db.query(models.AdminUser).filter(models.AdminUser.username == "admin").first()
        if not admin:
            hashed = hash_password("admin123")
            admin_user = models.AdminUser(username="admin", hashed_password=hashed)
            db.add(admin_user)
            db.commit()
            print("Default administrator created (username: admin, password: admin123)")
            
        # Check and populate default shop settings
        settings = db.query(models.ShopSettings).first()
        if not settings:
            shop_settings = models.ShopSettings(
                shop_name="My QR Shop",
                tagline="Scan to View Products",
                base_url="http://localhost:8000",
                contact_phone="+1 555-0199",
                contact_email="support@myqrshop.local",
                address="123 Retail Lane, Commerce City"
            )
            db.add(shop_settings)
            db.commit()
            print("Default shop settings initialized.")
    except Exception as e:
        print(f"Error seeding database: {e}")
    finally:
        db.close()

# Helper to render templates with default global context (Branding settings & Admin state)
def render_template(request: Request, template_name: str, context: dict, db: Session):
    settings = db.query(models.ShopSettings).first()
    
    session_cookie = request.cookies.get("admin_session")
    is_admin = False
    if session_cookie:
        is_admin = verify_session(session_cookie) is not None
        
    full_context = {
        "request": request,
        "shop_settings": settings,
        "is_admin": is_admin,
        **context
    }
    return templates.TemplateResponse(request=request, name=template_name, context=full_context)

# Helper to save uploaded files with safe uuid names
def save_file(upload_file: UploadFile, subfolder: str) -> Optional[str]:
    if not upload_file or not upload_file.filename:
        return None
        
    ext = os.path.splitext(upload_file.filename)[1].lower()
    if ext not in ['.jpg', '.jpeg', '.png', '.webp', '.gif']:
        return None # Only allow common image formats
        
    filename = f"{uuid.uuid4().hex}{ext}"
    folder_path = os.path.join("static", "uploads", subfolder)
    os.makedirs(folder_path, exist_ok=True)
    
    file_path = os.path.join(folder_path, filename)
    with open(file_path, "wb") as buffer:
        shutil.copyfileobj(upload_file.file, buffer)
        
    return f"/static/uploads/{subfolder}/{filename}"

# ==============================================================================
# PUBLIC ROUTES
# ==============================================================================

@app.get("/", response_class=HTMLResponse)
def index_page(request: Request, db: Session = Depends(get_db)):
    products = db.query(models.Product).order_by(models.Product.created_at.desc()).all()
    return render_template(request, "index.html", {"products": products}, db)

@app.get("/product/{product_code}", response_class=HTMLResponse)
def product_public_page(request: Request, product_code: str, db: Session = Depends(get_db)):
    product = db.query(models.Product).filter(models.Product.product_code == product_code).first()
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    return render_template(request, "product_public_detail.html", {"product": product}, db)

# Dynamic QR code generation endpoint
@app.get("/product/{product_code}/qr")
def generate_product_qr(product_code: str, download: bool = False, db: Session = Depends(get_db)):
    product = db.query(models.Product).filter(models.Product.product_code == product_code).first()
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
        
    settings = db.query(models.ShopSettings).first()
    base_url = settings.base_url if settings else "http://localhost:8000"
    
    # Target URL is base_url + /product/{product_code}
    target_url = f"{base_url.rstrip('/')}/product/{product_code}"
    
    # Generate QR Code
    qr = qrcode.QRCode(
        version=1,
        error_correction=qrcode.constants.ERROR_CORRECT_M, # medium error correction
        box_size=10,
        border=4
    )
    qr.add_data(target_url)
    qr.make(fit=True)
    
    # Dark indigo pixel fill for premium look
    img = qr.make_image(fill_color="#6d28d9", back_color="white")
    
    img_io = io.BytesIO()
    img.save(img_io, 'PNG')
    img_io.seek(0)
    
    headers = {}
    if download:
        headers["Content-Disposition"] = f'attachment; filename="qr_{product_code}.png"'
        
    return StreamingResponse(img_io, media_type="image/png", headers=headers)

# ==============================================================================
# AUTHENTICATION ROUTES
# ==============================================================================

@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request, db: Session = Depends(get_db)):
    session_cookie = request.cookies.get("admin_session")
    if session_cookie and verify_session(session_cookie):
        return RedirectResponse(url="/admin", status_code=303)
    return render_template(request, "login.html", {}, db)

@app.post("/login")
def login_post(
    request: Request,
    response: Response,
    username: str = Form(...),
    password: str = Form(...),
    db: Session = Depends(get_db)
):
    admin = db.query(models.AdminUser).filter(models.AdminUser.username == username).first()
    
    if not admin or not verify_password(password, admin.hashed_password):
        # Redisplay login page with error
        return templates.TemplateResponse(
            request=request,
            name="login.html",
            context={
                "error": "Invalid username or password credentials.",
                "username": username,
                "shop_settings": db.query(models.ShopSettings).first()
            }
        )
        
    # Valid login: set secure cookie session
    session_token = sign_session(username)
    response = RedirectResponse(url="/admin", status_code=303)
    response.set_cookie(key="admin_session", value=session_token, httponly=True, max_age=86400) # 24 hrs
    return response

@app.get("/logout")
def logout():
    response = RedirectResponse(url="/", status_code=303)
    response.delete_cookie("admin_session")
    return response

# ==============================================================================
# SECURE ADMIN CRUD ROUTES
# ==============================================================================

@app.get("/admin", response_class=HTMLResponse)
def admin_dashboard(
    request: Request,
    admin: models.AdminUser = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    products = db.query(models.Product).order_by(models.Product.created_at.desc()).all()
    return render_template(request, "admin_dashboard.html", {"products": products}, db)

# Add Product Form GET
@app.get("/admin/product/new", response_class=HTMLResponse)
def add_product_form(
    request: Request,
    admin: models.AdminUser = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    return render_template(request, "admin_product_form.html", {}, db)

# Add Product Post
@app.post("/admin/product/new")
def add_product_post(
    request: Request,
    product_code: Optional[str] = Form(None),
    name: str = Form(...),
    weight: Optional[str] = Form(None),
    description: Optional[str] = Form(None),
    image: UploadFile = File(...),
    admin: models.AdminUser = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    # Handle auto-generation of product code if empty
    if not product_code or not product_code.strip():
        # Generate format PROD-XXXX
        random_suffix = secrets.token_hex(3).upper()
        product_code = f"PROD-{random_suffix}"
    else:
        # Sanitize product code
        product_code = product_code.strip().replace(" ", "-").upper()
        
    # Enforce unique product code
    existing = db.query(models.Product).filter(models.Product.product_code == product_code).first()
    if existing:
        return render_template(request, "admin_product_form.html", {
            "error": f"Product Code '{product_code}' already exists. Please choose a different code.",
            "product": {"product_code": product_code, "name": name, "weight": weight, "description": description}
        }, db)
        
    # Save Image
    image_path = save_file(image, "products")
    if not image_path:
        return render_template(request, "admin_product_form.html", {
            "error": "A valid product image is required (JPG, PNG, WEBP, GIF).",
            "product": {"product_code": product_code, "name": name, "weight": weight, "description": description}
        }, db)
        
    new_product = models.Product(
        product_code=product_code,
        name=name,
        weight=weight,
        description=description,
        image_path=image_path
    )
    
    db.add(new_product)
    db.commit()
    return RedirectResponse(url="/admin", status_code=303)

# Edit Product Form GET
@app.get("/admin/product/edit/{product_code}", response_class=HTMLResponse)
def edit_product_form(
    request: Request,
    product_code: str,
    admin: models.AdminUser = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    product = db.query(models.Product).filter(models.Product.product_code == product_code).first()
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
        
    return render_template(request, "admin_product_form.html", {"product": product}, db)

# Edit Product Post
@app.post("/admin/product/edit/{product_code}")
def edit_product_post(
    request: Request,
    product_code: str,
    name: str = Form(...),
    weight: Optional[str] = Form(None),
    description: Optional[str] = Form(None),
    image: UploadFile = File(None),
    admin: models.AdminUser = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    product = db.query(models.Product).filter(models.Product.product_code == product_code).first()
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
        
    # If a new file is uploaded, replace existing path
    image_path = save_file(image, "products")
    if image_path:
        # Delete old image file physically if it exists and is different
        if product.image_path and os.path.exists(product.image_path.lstrip("/")):
            try:
                os.remove(product.image_path.lstrip("/"))
            except Exception as e:
                print(f"Error removing old image: {e}")
        product.image_path = image_path
        
    product.name = name
    product.weight = weight
    product.description = description
    
    db.commit()
    return RedirectResponse(url="/admin", status_code=303)

# Delete Product
@app.get("/admin/product/delete/{product_code}")
def delete_product(
    product_code: str,
    admin: models.AdminUser = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    product = db.query(models.Product).filter(models.Product.product_code == product_code).first()
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
        
    # Delete image file physically
    if product.image_path and os.path.exists(product.image_path.lstrip("/")):
        try:
            os.remove(product.image_path.lstrip("/"))
        except Exception as e:
            print(f"Error deleting image file: {e}")
            
    db.delete(product)
    db.commit()
    return RedirectResponse(url="/admin", status_code=303)

# ==============================================================================
# SECURE SETTINGS ROUTES
# ==============================================================================

# Settings Form GET
@app.get("/admin/settings", response_class=HTMLResponse)
def settings_form(
    request: Request,
    admin: models.AdminUser = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    return render_template(request, "admin_shop_settings.html", {}, db)

# Settings Update Post
@app.post("/admin/settings")
def settings_post(
    request: Request,
    shop_name: str = Form(...),
    tagline: Optional[str] = Form(None),
    base_url: str = Form(...),
    logo_image: UploadFile = File(None),
    banner_image: UploadFile = File(None),
    contact_phone: Optional[str] = Form(None),
    contact_email: Optional[str] = Form(None),
    address: Optional[str] = Form(None),
    admin: models.AdminUser = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    settings = db.query(models.ShopSettings).first()
    if not settings:
        settings = models.ShopSettings()
        db.add(settings)
        
    settings.shop_name = shop_name
    settings.tagline = tagline
    settings.base_url = base_url
    settings.contact_phone = contact_phone
    settings.contact_email = contact_email
    settings.address = address
    
    # Save Logo file
    logo_path = save_file(logo_image, "shop")
    if logo_path:
        settings.logo_path = logo_path
        
    # Save Banner file
    banner_path = save_file(banner_image, "shop")
    if banner_path:
        settings.banner_path = banner_path
        
    db.commit()
    
    return render_template(request, "admin_shop_settings.html", {"success": "Shop settings updated successfully!"}, db)

# Security / Password Post
@app.post("/admin/settings/password")
def change_password(
    request: Request,
    current_password: str = Form(...),
    new_password: str = Form(...),
    confirm_password: str = Form(...),
    admin: models.AdminUser = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    if not verify_password(current_password, admin.hashed_password):
        return render_template(request, "admin_shop_settings.html", {"error": "Authentication failed: Current password is incorrect."}, db)
        
    if len(new_password) < 6:
        return render_template(request, "admin_shop_settings.html", {"error": "Validation failed: New password must be at least 6 characters long."}, db)
        
    if new_password != confirm_password:
        return render_template(request, "admin_shop_settings.html", {"error": "Validation failed: New password and confirmation do not match."}, db)
        
    admin.hashed_password = hash_password(new_password)
    db.commit()
    
    return render_template(request, "admin_shop_settings.html", {"success": "Security password changed successfully!"}, db)
