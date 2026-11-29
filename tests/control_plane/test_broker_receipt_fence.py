import pytest

from src.control_plane.usage_receipt import UsageReceipt
from src.harnesses.budgeted_model import BrokerReceiptPolicy, BudgetedModel, consume_reserved_call
from src.harnesses.contracts import HarnessError, ModelCall, Pricing
from tests.control_plane.test_first_model_policy import launch

_KEY = b"broker-fence-fixture-test-key-only"


@pytest.mark.parametrize("behavior", ["signed", "unsigned", "mismatched"])
async def test_required_broker_receipt_fences_worker_result(tmp_path, behavior):
    _, ledger, account, attempt, rates, grant, _ = launch(tmp_path)

    class BrokerModel:
        pricing = Pricing(
            max_input_tokens=20,
            max_output_tokens=5,
            input_microusd_per_token=2,
            output_microusd_per_token=1,
        )

        async def call(self, system, history, tools):
            reserved = consume_reserved_call(self)
            reserved.authorize_send()
            if behavior != "unsigned":
                receipt = UsageReceipt(
                    reservation=reserved.key,
                    tenant=account.tenant,
                    job=account.job,
                    run=account.run,
                    attempt=attempt.number,
                    approval=grant.key,
                    provider=rates.provider,
                    model=rates.model,
                    rate_version=rates.version,
                    project="project-fixture",
                    upstream_id="req-fixture",
                    input_tokens=4,
                    output_tokens=2,
                )
                reserved.settle_receipt(receipt, tag=receipt.sign(_KEY))
            result = ModelCall(name="observe", arguments="{}", input_tokens=4, output_tokens=2)
            return (
                result.model_copy(update={"input_tokens": 3})
                if behavior == "mismatched"
                else result
            )

    model = BudgetedModel(
        BrokerModel(),
        ledger,
        account,
        rates,
        attempt=attempt,
        approval=grant,
        broker_receipts=BrokerReceiptPolicy(project="project-fixture", key=_KEY),
    )
    if behavior == "signed":
        result = await model.call("", [], [])
        assert result.input_tokens == 4
    else:
        with pytest.raises(HarnessError, match="authenticated_broker_usage_required"):
            await model.call("", [], [])
    assert ledger.totals(account) == (45 if behavior == "unsigned" else 10,) * 2
