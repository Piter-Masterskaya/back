import asyncio
import logging
import os
import subprocess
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
        msg = f'process {script_path_str} завершился с кодом ошибки '\
              f'{result.returncode}\n'\
              f'STDOUT:\n{result.stdout}\n'\
              f'STDERR:\n{result.stderr}'
        logger.error(msg)
        return msg
    logger.info(f'{script_path_str}: OK ({len(result.stdout)} симв. вывода)')
    return result.stdout


@celery_app.task(name='parsers.save')
def save_result(parser_result: str, script_pass: str) -> str:
    """сохранение результата - на данный момент отправка в бота."""
    payload = {
        'event': {
            'title': 'Результат парсера',
            'venue': script_pass,
            'description': parser_result[:1000],
        }
    }

    async def _async_send_notification():
        return await send_notification('new', payload)

    try:
        message_id = asyncio.run(_async_send_notification())
        return f'Отправлено, message_id = {message_id}'

    except Exception as e:
        return f'Возникла ошибка {e}'


@celery_app.task(name='parsers.initial')
def initial_parsers_run():
    """Сelery task, собирающая парсеры запускающая таски для каждого отдельно."""
    passes = find_passes()
    for script_pass in passes:
        (run_single_parser.s(script_pass) | save_result.s(script_pass)).apply_async()


if __name__ == '__main__':
    initial_parsers_run.delay()
