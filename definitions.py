import os

from dotenv import load_dotenv

ROOT_DIR = os.path.dirname(os.path.abspath(__file__))  # To always find project root

load_dotenv(dotenv_path=os.path.join(ROOT_DIR, ".env"))
