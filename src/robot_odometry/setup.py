from setuptools import find_packages, setup


package_name = "robot_odometry"


setup(
    name=package_name,

    version="0.1.0",

    packages=find_packages(
        exclude=["test"],
    ),

    data_files=[
        (
            "share/ament_index/resource_index/packages",
            ["resource/" + package_name],
        ),
        (
            "share/" + package_name,
            ["package.xml"],
        ),
    ],

    install_requires=[
        "setuptools",
    ],
    extras_require={'test': ['pytest']},

    zip_safe=True,

    maintainer="poom",

    maintainer_email="poom@todo.todo",

    description=(
        "Mecanum wheel encoder odometry "
        "for Greenhouse Logistics AMR."
    ),

    license="MIT",

    entry_points={
        "console_scripts": [
            "mecanum_odometry = "
            "robot_odometry.mecanum_odometry_node:main",
        ],
    },
)
