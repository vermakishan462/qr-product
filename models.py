import datetime
from sqlalchemy import Column, Integer, String, Text, DateTime
from database import Base

class AdminUser(Base):
    __tablename__ = "admin_users"

    id = Column(Integer, primary_key=True, index=True)
    username = Column(String, unique=True, index=True, nullable=False)
    hashed_password = Column(String, nullable=False)

class ShopSettings(Base):
    __tablename__ = "shop_settings"

    id = Column(Integer, primary_key=True, index=True)
    shop_name = Column(String, default="My QR Shop", nullable=False)
    tagline = Column(String, default="Scan to View Products", nullable=True)
    logo_path = Column(String, nullable=True) # relative path to static folder (e.g., "/static/uploads/shop/logo.png")
    banner_path = Column(String, nullable=True) # relative path to static folder
    base_url = Column(String, default="http://localhost:8000", nullable=False)
    contact_phone = Column(String, nullable=True)
    contact_email = Column(String, nullable=True)
    address = Column(Text, nullable=True)

class Product(Base):
    __tablename__ = "products"

    id = Column(Integer, primary_key=True, index=True)
    product_code = Column(String, unique=True, index=True, nullable=False) # e.g., PROD-001
    name = Column(String, index=True, nullable=False)
    weight = Column(String, nullable=True) # e.g., "500g", "1.2kg"
    description = Column(Text, nullable=True)
    image_path = Column(String, nullable=True) # relative path to static folder (e.g., "/static/uploads/products/xyz.jpg")
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)
