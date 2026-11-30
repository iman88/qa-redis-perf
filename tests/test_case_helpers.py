"""COMMAND and PARAMS text is generated from PARAMS, so it cannot drift from what run() executes."""

from benchmark.case import benchmark_command, format_params, memtier_args, memtier_command


def test_benchmark_command_shows_sweeps_as_sets():
    params = {"commands": ["set", "get"], "requests": 500_000, "clients": [1, 10, 50]}

    assert benchmark_command(params) == "redis-benchmark -t set,get -n 500,000 -c {1,10,50}"


def test_benchmark_command_flag_order_and_extra_text():
    params = {"keyspace": 100_000, "commands": ["get"], "pipeline": 1, "requests": 100}

    assert benchmark_command(params, extra="(x 5)") == "redis-benchmark -t get -n 100 -P 1 -r 100,000 (x 5)"


def test_memtier_args_keep_the_order_memtier_was_always_called_with():
    params = {"ratio": "1:4", "clients": 50, "threads": 4, "test_time": 60, "key_pattern": "R:R", "key_maximum": 100_000}

    assert memtier_args(params) == [
        "--ratio=1:4", "-c", "50", "-t", "4", "--test-time=60", "--key-pattern=R:R", "--key-maximum=100000",
    ]  # fmt: skip
    assert memtier_command(params).startswith("memtier_benchmark --ratio=1:4 -c 50")


def test_format_params_is_readable():
    text = format_params({"commands": ["set"], "requests": 100_000, "traffic": {"clients": 50}, "pipeline": [1, 8]})

    assert text == "commands=set | requests=100,000 | traffic=(clients: 50) | pipeline={1,8}"


def test_nested_params_read_as_text_not_python_dicts():
    params = {"workloads": {"light_GET": {"commands": ["get"], "requests": 200_000}}, "keyspace": {"single": None}}

    text = format_params(params)

    assert text == "workloads=(light_GET: (commands: get, requests: 200,000)) | keyspace=(single: none)"
    assert "{'" not in text and "[" not in text


def test_no_case_shows_python_syntax_in_its_parameters(cases):
    for case in cases.values():
        text = format_params(case.params) + format_params(case.thresholds)
        assert "{'" not in text and "['" not in text, f"{case.code}: {text}"


def test_test_case_catalogue_in_docs_is_up_to_date(cases):
    from analysis.catalogue import OUT, render

    assert OUT.read_text(encoding="utf-8") == render(cases), "run: python -m analysis.catalogue"


def test_every_case_command_mentions_its_main_tool(cases):
    tools = ("redis-benchmark", "memtier_benchmark", "locust", "redis-py", "redis-cli", "Run traffic")
    for case in cases.values():
        assert any(tool in case.command for tool in tools), case.code
