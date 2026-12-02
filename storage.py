import json 
from pathlib import Path
import threading

BASE_DIR = Path(__file__).resolve().parent #getting absolute route
HISTORY_PATH = BASE_DIR / "data" / "chat_history.jsonl" #model for the route of our file
_STORAGE_LOCK = threading.Lock() #creating lock bc of multiple threads


def init_storage():
    with _STORAGE_LOCK:
        HISTORY_PATH.parent.mkdir(parents=True, exist_ok=True) #in folder data we create the necessary folders
        HISTORY_PATH.touch(exist_ok=True) #creating the empty file, and keeping the content if it aready exists

def validate_message(message):
    required_fields = {"id","username", "text", "timestamp"}
    if not isinstance(message, dict):
        raise ValueError("Message must be a dictionary")
    if set(message.keys()) != required_fields: #checking if the message have all the fields
        raise ValueError("Message must contain exactly: id, username, text, timestamp")
    if not all(isinstance(value,str) for value in message.values()):
        raise ValueError("All message values must be strings")

def save_message(message):
    validate_message(message)
    with _STORAGE_LOCK: #keeping writing secure, and releasing it after finishing
        needs_newline = False
        if HISTORY_PATH.exists():
            with HISTORY_PATH.open("rb") as check_file:
                check_file.seek(0, 2)
                file_size = check_file.tell()
                if file_size > 0:
                    check_file.seek(-1, 2)
                    last_byte = check_file.read(1)
                    needs_newline = last_byte != b"\n"
        with HISTORY_PATH.open("a", encoding="utf-8") as history_file: #appending and saving messages
            if needs_newline:
                history_file.write("\n")
            json.dump(message, history_file,ensure_ascii=False) #writing the dictionary as JSON and allowing to add more characters ("ñ" & emojis)
            history_file.write("\n") 

def get_recent_messages(limit=50):  #reading history file
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 0:
        raise ValueError("limit must be a non-negative integer")

    if limit == 0: #to not have errors with limit = 0
        return []

    messages = []

    with _STORAGE_LOCK:
        with HISTORY_PATH.open("r", encoding="utf-8") as history_file:
            for line in history_file:  #for to read all lines of the file
                try: #in case of a line having a incomplete JSON
                    message = json.loads(line)   #turning each line from json to dictionary
                    validate_message(message) 
                    messages.append(message)
                except ValueError:
                    print("Warning: skipping an invalid history record.")

    return messages[-limit:]  #wil retrieve the last msgs keeping the order



if __name__ == "__main__":#the script will only work if it's executed
    init_storage()

    print(get_recent_messages(0))
    print(get_recent_messages(1))