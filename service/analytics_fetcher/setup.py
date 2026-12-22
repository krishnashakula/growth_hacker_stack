from setuptools import find_packages, setup

setup(
    name="analytics_fetcher",
    version="1.0.0",
    packages=find_packages(exclude=["tests"]),
    install_requires=[
        line.strip()
        for line in open("requirements.txt")
        if line.strip() and not line.startswith("#")
    ],
)
