import asyncio
import json
import logging
import os
import subprocess
from datetime import datetime
from json import JSONDecodeError

import sys
from pathlib import Path

from celery import Celery
from telegram_module.bot.sender import send_notification

logger = logging.getLogger(__name__)

DEFAULT_PARSER_PATH_KEY = 'experiments'
PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_TIMEOUT = 250

celery_app = Celery(
    "parser_app",
    broker=f"sqla+sqlite:///{(PROJECT_ROOT / 'celery_broker.db').as_posix()}",
    backend=f"db+sqlite:///{(PROJECT_ROOT / 'celery_results.db').as_posix()}",
)

celery_app.conf.task_serializer = 'json'
celery_app.conf.result_serializer = 'json'
celery_app.conf.accept_content = ['json']
celery_app.conf.timezone = 'Europe/Moscow'
celery_app.conf.enable_utc = True

celery_app.conf.beat_schedule = {
    'fetch-parsers-every-600-min': {
        'task': 'parsers.initial',
        'schedule': 600 * 60
    },
}


def find_passes(root=PROJECT_ROOT, parsers_unique_dir_key=DEFAULT_PARSER_PATH_KEY):
    """Поиск исполняемых файлов парсеров (имеющих имя parser.py) в папках."""
    return [os.path.join(root, file)
            for root, dirs, files in os.walk(os.path.join(root, parsers_unique_dir_key))
            for file in files if file.lower() == 'parser.py']


@celery_app.task(name='parsers.run_single')
def run_single_parser(script_path_str: str) -> str:
    """Запуск отдельного парсера в виде celery-задачи."""
    script_path = Path(script_path_str).resolve()

    if not script_path.exists():
        logger.error(f'Файл не найден: {script_path}')
        return f'Файл не найден: {script_path}'

    result = subprocess.run([sys.executable, str(script_path)],
                            capture_output=True, text=True,
                            cwd=script_path.parent)
    if result.returncode != 0:
        msg = f'process {script_path_str} завершился с кодом ошибки ' \
              f'{result.returncode}\n' \
              f'STDOUT: \n{result.stdout}\n' \
              f'STDERR: \n{result.stderr}'
        logger.error(msg)
        return msg
    logger.info(f'{script_path_str}: OK ({len(result.stdout)} симв. вывода)')

    json_path = script_path.parent / 'data' / 'sample_output.json'
    if not json_path.exists():
        logger.warning(f'не найден предполагаемый файл с результатами {json_path}')
        return result.stdout
    try:
        json_data = json.loads(json_path.read_text(encoding='utf-8'))
        return json_data
    except JSONDecodeError:
        logger.error(f'записанный парсером json-файл {json_path} не валиден')
        return result.stdout


@celery_app.task(name='parsers.save')
def save_result(parser_json_object, script_pass: str) -> list:
    """сохранение результата - на данный момент отправка в бота."""
    log_res = []

    async def _async_send_notification(payload_data):
        return await send_notification('new', payload_data)

    if not isinstance(parser_json_object, list):
        msg = (f'Парсер {script_pass} вернул не список: \n '
               f'{str(parser_json_object)[:500]}')
        logger.error(msg)
        return msg

    for event in parser_json_object:
        starts_at = event.get('starts_at')
        date, time = None, None
        if starts_at:
            starts_at_dt = datetime.fromisoformat(starts_at)
            date, time = starts_at_dt.date(), starts_at_dt.time()
        payload = {
            'event': {
                'cast': None,
                'date': date,
                'time': time,
                'ticket_url': event.get('ticket_url'),
                'source_url': event.get('url'),
                'title': event.get('title', 'Результат парсера'),
                'venue': event.get('description'),
                'description': event.get('description'),
            },
            'changes': {},
        }

        try:
            message_id = asyncio.run(_async_send_notification(payload))
            log_res.append(f'Отправлено, message_id = {message_id}')

        except Exception as e:
            log_res.append(f'Возникла ошибка {e}')

    return log_res


@celery_app.task(name='parsers.initial')
def initial_parsers_run():
    """Сelery task, собирающая парсеры запускающая таски для каждого отдельно."""
    passes = find_passes()
    for script_pass in passes:
        (run_single_parser.s(script_pass) | save_result.s(script_pass)).apply_async()


if __name__ == '__main__':
    initial_parsers_run.delay()
