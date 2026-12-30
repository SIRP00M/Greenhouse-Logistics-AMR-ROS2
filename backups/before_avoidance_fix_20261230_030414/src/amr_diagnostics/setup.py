from setuptools import find_packages, setup

package_name = "amr_diagnostics"

setup(
    name=package_name,
    version="0.1.0",
    packages=find_packages(exclude=["test"]),
    data_files=[
        ("share/ament_index/resource_index/packages", ["resource/" + package_name]),
        ("share/" + package_name, ["package.xml"]),
    ],
    install_requires=["setuptools"],
    extras_require={"test": ["pytest"]},
    zip_safe=True,
    maintainer="poom",
    maintainer_email="poom@example.com",
    description="Bounded research logger and Raspberry Pi system metrics.",
    license="MIT",
    entry_points={
        "console_scripts": [
            "research_logger = amr_diagnostics.research_logger:main",
        ],
    },
)
