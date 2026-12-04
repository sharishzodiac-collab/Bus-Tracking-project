
import os
import mysql.connector
from mysql.connector import pooling

db_pool = pooling.MySQLConnectionPool(
    pool_name="bus_tracking_pool",
    pool_size=5,
    host=os.getenv("DB_HOST", "localhost"),
    port=int(os.getenv("DB_PORT", "3306")),
    user=os.getenv("DB_USER", "root"),
    password=os.environ["DB_PASSWORD"],
    database="bus_tracking_db",
)

def get_connection():
    return db_pool.get_connection()
