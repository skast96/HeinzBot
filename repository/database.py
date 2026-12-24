import os
from contextlib import contextmanager
from datetime import datetime

import pymysql.cursors

from utils.api_key_reader import read_env_secret
from utils.decorators import Singleton


@Singleton
class Database:
    """
    All methods block, so call them with asyncio.to_thread.
    Every operation uses its own connection, as commands run concurrently and connections can't be shared.
    """

    def __init__(self):
        self.create_media_table()
        self.create_remind_me_jobs_table()

    @contextmanager
    def _cursor(self):
        connection = pymysql.connect(host=os.getenv("DB_HOST"),
                                     user=os.getenv("MYSQL_USER"),
                                     password=read_env_secret("MYSQL_PASSWORD"),
                                     database=os.getenv("MYSQL_DATABASE"),
                                     connect_timeout=10,
                                     read_timeout=30,
                                     write_timeout=30,
                                     cursorclass=pymysql.cursors.DictCursor)
        with connection:
            with connection.cursor() as cursor:
                yield cursor
            # connection is not autocommit by default. So you must commit to save
            # your changes.
            connection.commit()

    def create_remind_me_jobs_table(self):
        with self._cursor() as cursor:
            cursor.execute("""create table if not exists remind_me_jobs
                            (
                            id int auto_increment
                                primary key,
                            chat_id varchar(30) not null,
                            message_id varchar(30) not null,
                            user_id varchar(30) null,
                            username varchar(255) null,
                            specified_message text null,
                            trigger_time timestamp not null,
                            created_at timestamp null
                        );""")

    def insert_into_remind_me_jobs(self, chat_id, message_id, user_id, username, specified_message, trigger_time):
        with self._cursor() as cursor:
            sql = "INSERT INTO `remind_me_jobs` (`chat_id`, `message_id`, `user_id`, `username`, " \
                  "`specified_message`, `trigger_time`, `created_at`) VALUES (%s, %s, %s, %s, %s, %s, %s)"
            cursor.execute(sql, (chat_id, message_id, user_id, username, specified_message, trigger_time,
                                 datetime.now()))
            return cursor.lastrowid

    def get_remind_me_job_by_id(self, db_job_id):
        with self._cursor() as cursor:
            cursor.execute("SELECT * FROM `remind_me_jobs` WHERE `id`=%s LIMIT 1;", (db_job_id,))
            return cursor.fetchone()

    def get_remind_me_jobs(self):
        with self._cursor() as cursor:
            cursor.execute("SELECT trigger_time, id FROM `remind_me_jobs`;")
            return cursor.fetchall()

    def delete_remind_me_job_by_id(self, db_job_id):
        with self._cursor() as cursor:
            cursor.execute("DELETE FROM `remind_me_jobs` WHERE `id`=%s;", (db_job_id,))

    def create_media_table(self):
        with self._cursor() as cursor:
            cursor.execute("""create table if not exists media
                            (
                            id int auto_increment
                                primary key,
                            deleted bool default false null,
                            chat_id varchar(30) null,
                            username varchar(30) null,
                            user_id varchar(30) null,
                            created_at timestamp null,
                            message_id varchar(30) null,
                            type varchar(20) null,
                            command varchar(255) null,
                            searchtext varchar(255) null
                        );""")

    def insert_into_media(self, chat_id, message_id, command, username, user_id, type, searchtext):
        with self._cursor() as cursor:
            sql = "INSERT INTO `media` (`chat_id`, `message_id`, `command`, `username`, `user_id`, `created_at`, `type`, `searchtext`) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)"
            cursor.execute(sql, (chat_id, message_id, command, username, user_id, datetime.now(), type,
                                 searchtext.lower()[:255]))

    def get_from_media_by_command(self, chat_id, searchtext):
        with self._cursor() as cursor:
            sql = "SELECT `chat_id`, `message_id` FROM `media` WHERE `chat_id`=%s AND `deleted`=false AND `searchtext` LIKE CONCAT('%%',%s,'%%');"
            cursor.execute(sql, (chat_id, searchtext.lower()))
            return cursor.fetchall()

    def delete_from_media_by_command(self, chat_id, searchtext):
        with self._cursor() as cursor:
            sql = "UPDATE media SET deleted = true WHERE `chat_id`=%s AND `searchtext` = %s;"
            cursor.execute(sql, (chat_id, searchtext.lower()))
