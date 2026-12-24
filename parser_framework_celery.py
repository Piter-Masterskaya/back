import os
import subprocess
<<<<<<< HEAD
import sys
from pathlib import Path

from celery import Celery
=======
from pathlib import Path

from celery import Celery
from celery.contrib.pytest import celery_app
>>>>>>> 9319080afdcd959253ecb4a25f627961a85998db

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
<<<<<<< HEAD
    script_path = Path(script_path_str).resolve()

    if not script_path.exists():
        return f"Файл не найден: {script_path}"

    result = subprocess.run([sys.executable, str(script_path)],
                            capture_output=True, text=True,
                            cwd=script_path.parent)
    if result.returncode != 0:
        return (f'process {script_path_str} завершился с кодом ошибки '
              f'{result.returncode}\n'
                f'STDOUT:\n{result.stdout}\n'
                f'STDERR:\n{result.stderr}')
=======
    result = subprocess.run(['python', script_path_str],
                            capture_output=True, text=True,)
    if result.returncode != 0:
        return (f'process {script_path_str} завершился с кодом ошибки '
              f'{result.returncode}')
>>>>>>> 9319080afdcd959253ecb4a25f627961a85998db
    return result.stdout

@celery_app.task(name='parsers.save')
def save_result(parser_result: str) -> str:
    """Пока заглушка для прекоммита - хочу посмотреть как бота сделали"""
    pass

def run_parsers_celery():
    passes = find_passes()
<<<<<<< HEAD
    results_logs = []
    for script_pass in passes:
        r = (run_single_parser.s(script_pass) | save_result.s()).apply_async()
        results_logs.append((script_pass, r))

    for path, r in results_logs:
        try:
            r.get(timeout=100)
            print(f'OK: {path}')
        except TimeoutError as e:
            print(f'Timeout: {path}')
            print(f'Error: {e}')

        except Exception as e:
            print(f'Error: {path}')
            print(f'Error EXC: {e}')
=======
    for script_pass in passes:
        (run_single_parser.s(script_pass) | save_result.s()).apply_async()
>>>>>>> 9319080afdcd959253ecb4a25f627961a85998db




if __name__ == '__main__':
    run_parsers_celery()
