
from database import get_connection

connection = get_connection()

try:
    cursor = connection.cursor()
    cursor.execute("SELECT DATABASE()")
    print("Connected to:", cursor.fetchone()[0])
    cursor.close()
finally:
    connection.close()
