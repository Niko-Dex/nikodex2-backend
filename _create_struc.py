import os

from sqlalchemy import create_engine
from dotenv import load_dotenv

from  common.models import Base

load_dotenv()

connection_str = "mariadb+pymysql://{}:{}@{}:{}/{}".format(
    os.environ["MYSQL_USER"],
    os.environ["MYSQL_PASS"],
    os.environ["MYSQL_URI"],
    os.environ["MYSQL_PORT"],
    "nikodex",
)

engine = create_engine(connection_str, echo=True)

print("Creating tables..")

Base.metadata.create_all(bind=engine)

print("Created tables")
