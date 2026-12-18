import pathlib

from setuptools import find_packages, setup


def read(name, encoding="utf-8"):
    filename = pathlib.Path(__file__).absolute().parent / name
    with open(filename, "r", encoding=encoding) as f:
        return f.read()


REQUIREMENTS = [
    "slack-sdk>=3.53.0",
    "slackeventsapi>=3.0.3",
    "aiohttp>=3.14.5",
    "markdown>=3.10.2",
]

setup(
    name="errbot-backend-slackv3",
    version="0.3.2",
    description="Errbot SlackV3 backend plugin",
    author="Errbot",
    packages=find_packages(where="src"),
    package_dir={"": "src"},
    package_data={"slackv3": ["*.plug"]},
    include_package_data=True,
    install_requires=REQUIREMENTS,
    python_requires=">=3.12",
    long_description_content_type="text/markdown",
    long_description=read("README.md"),
    entry_points={
        "errbot.backend_plugins": [
            "slack = slackv3:SlackBackend",
        ]
    },
)
