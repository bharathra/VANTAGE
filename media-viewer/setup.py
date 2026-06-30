from setuptools import setup

setup(
    name='vantage',
    version='1.0.0',
    py_modules=['main'],
    entry_points={
        'console_scripts': [
            'vantage=main:main',
        ],
    },
)
