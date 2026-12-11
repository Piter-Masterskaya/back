import os
import subprocess
from pathlib import Path

from celery import Celery
from celery.contrib.pytest import celery_app

DEFAULT_PARSER_PATH_KEY = 'experiments'



celery_app = Celery(
    "parser_app",
    broker="sqla+sqlite:///celery_broker.db",
    backend="db+sqlite:///celery_results.db",
)

celery_app.conf.task_serializer = 'json'
celery_app.conf.result_serializer = 'json'
celery_app.conf.accept_content = ['json']
celery_app.conf.accept_timezone = 'Europe/Moscow'
celery_app.conf.enable_utc = True

celery_app.conf.beat_schedule = {'fetch-parsers-every-600-min':
                                     {'task': 'parsers.run',
                                      'schedule': 600 * 60},
                                 }


def find_passes(root='.', parsers_unique_dir_key=DEFAULT_PARSER_PATH_KEY):
    return [os.path.join(root, file)
            for root, dirs, files in os.walk(os.path.join(root, parsers_unique_dir_key))
            for file in files if file.lower() == 'parser.py']


def run_parser_simple():
    passes = find_passes()
    for path in passes:
        path_object = Path(path)
        if not path_object.exists():
            print(f'path {path} does not exist')
            continue

        result = subprocess.run(['python', str(path)], capture_output=True)
        if result.returncode != 0:
            print(f'process {str(path)} завершился с кодом ошибки {result.returncode}')

@celery_app.task(name='parsers.run')
def run_single_parser(script_path_str: str) -> str:
    result = subprocess.run(['python', script_path_str],
                            capture_output=True, text=True,)
    if result.returncode != 0:
        return (f'process {script_path_str} завершился с кодом ошибки '
              f'{result.returncode}')
    return result.stdout

@celery_app.task(name='parsers.save')
def save_result(parser_result: str) -> str:
    """Пока заглушка для прекоммита - хочу посмотреть как бота сделали"""
    pass

def run_parsers_celery():
    passes = find_passes()
    for script_pass in passes:
        (run_single_parser.s(script_pass) | save_result.s()).apply_async()




if __name__ == '__main__':
    run_parsers_celery()
