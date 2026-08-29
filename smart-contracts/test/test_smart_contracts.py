import subprocess
import json
import os
import sys
import time
import pytest
from web3 import Web3

BUILD_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "build")
ANVIL_PATH = os.path.expanduser("~/.foundry/bin/anvil")
SOLC_PATH = os.path.expanduser("~/.solc-select/artifacts/solc-0.8.24/solc-0.8.24")
CONTRACTS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "contracts")

@pytest.fixture(scope="session")
def compiled_contracts():
    os.makedirs(BUILD_DIR, exist_ok=True)
    sol_files = [os.path.join(CONTRACTS_DIR, f) for f in os.listdir(CONTRACTS_DIR) if f.endswith(".sol")]
    cmd = [
        SOLC_PATH,
        "--abi",
        "--bin",
        "-o",
        BUILD_DIR,
        "--overwrite",
        *sol_files
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"Solidity compilation failed:\n{res.stderr}")
    
    contracts = {}
    for name in ["ProjectX", "MultiSigWallet", "FundAllocation", "LTCIMNFT", "Migrations"]:
        abi_path = os.path.join(BUILD_DIR, f"{name}.abi")
        bin_path = os.path.join(BUILD_DIR, f"{name}.bin")
        if os.path.exists(abi_path) and os.path.exists(bin_path):
            with open(abi_path, "r") as f:
                abi = json.load(f)
            with open(bin_path, "r") as f:
                bytecode = f.read().strip()
            contracts[name] = {"abi": abi, "bin": bytecode}
    return contracts

@pytest.fixture(scope="session")
def anvil_node():
    port = 8565
    proc = subprocess.Popen(
        [ANVIL_PATH, "--port", str(port), "--accounts", "10", "--balance", "10000", "--silent"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL
    )
    time.sleep(1.0)
    
    rpc_url = f"http://127.0.0.1:{port}"
    w3 = Web3(Web3.HTTPProvider(rpc_url))
    assert w3.is_connected(), "Failed to connect to Anvil node"
    
    yield {"w3": w3, "accounts": w3.eth.accounts}
    
    proc.terminate()
    proc.wait()

@pytest.fixture
def w3(anvil_node):
    return anvil_node["w3"]

@pytest.fixture
def accounts(anvil_node):
    return anvil_node["accounts"]

# -------------------------------------------------------------
# Tests for ProjectX
# -------------------------------------------------------------

def test_projectx_lifecycle(compiled_contracts, w3, accounts):
    owner = accounts[0]
    donor1 = accounts[1]
    donor2 = accounts[2]
    beneficiary = accounts[3]

    ProjectX = w3.eth.contract(
        abi=compiled_contracts["ProjectX"]["abi"],
        bytecode=compiled_contracts["ProjectX"]["bin"]
    )

    # Deploy contract
    tx_hash = ProjectX.constructor().transact({"from": owner})
    receipt = w3.eth.wait_for_transaction_receipt(tx_hash)
    contract = w3.eth.contract(address=receipt.contractAddress, abi=compiled_contracts["ProjectX"]["abi"])

    assert contract.functions.projectsCount().call() == 0
    assert contract.functions.contractOwner().call() == owner

    # Create Project 1
    tx = contract.functions.createProject("Oxygen Relief", "Providing oxygen concentrators").transact({"from": donor1})
    w3.eth.wait_for_transaction_receipt(tx)

    assert contract.functions.projectsCount().call() == 1
    title, desc, proj_owner, status, eth_contrib = contract.functions.getProjectDetails(1).call()
    assert title == "Oxygen Relief"
    assert desc == "Providing oxygen concentrators"
    assert proj_owner == donor1
    assert status == 1  # OPEN
    assert eth_contrib == 0

    # Create Project 2 with target and future deadline
    now = w3.eth.get_block('latest')['timestamp']
    future_deadline = now + 86400
    tx2 = contract.functions.createProjectWithTarget(
        "Food Drive", "Community kitchen supplies", w3.to_wei(10, 'ether'), future_deadline
    ).transact({"from": donor2})
    w3.eth.wait_for_transaction_receipt(tx2)
    assert contract.functions.projectsCount().call() == 2

    # Contribute Ether to Project 1
    contrib1 = w3.to_wei(2.5, 'ether')
    tx_c1 = contract.functions.contributeEther(1).transact({"from": donor2, "value": contrib1})
    receipt_c1 = w3.eth.wait_for_transaction_receipt(tx_c1)
    assert receipt_c1.status == 1

    # Second contribution from donor2
    contrib2 = w3.to_wei(1.5, 'ether')
    tx_c2 = contract.functions.contributeEther(1).transact({"from": donor2, "value": contrib2})
    w3.eth.wait_for_transaction_receipt(tx_c2)

    # Contribution from donor1
    contrib3 = w3.to_wei(3.0, 'ether')
    tx_c3 = contract.functions.contributeEther(1).transact({"from": donor1, "value": contrib3})
    w3.eth.wait_for_transaction_receipt(tx_c3)

    # Verify balances and contributors
    total_proj1 = contrib1 + contrib2 + contrib3
    assert contract.functions.getProjectBalance(1).call() == total_proj1
    assert contract.functions.getContribution(1, donor2).call() == contrib1 + contrib2
    assert contract.functions.getContribution(1, donor1).call() == contrib3
    assert contract.functions.getContributorCount(1).call() == 2

    contributors = contract.functions.getContributors(1).call()
    assert donor2 in contributors
    assert donor1 in contributors

    # Partial Release Funds to Beneficiary by project owner (donor1)
    release_amount = w3.to_wei(2.0, 'ether')
    initial_ben_bal = w3.eth.get_balance(beneficiary)
    tx_rel = contract.functions.releaseFunds(1, beneficiary, release_amount).transact({"from": donor1})
    w3.eth.wait_for_transaction_receipt(tx_rel)

    assert w3.eth.get_balance(beneficiary) == initial_ben_bal + release_amount
    assert contract.functions.getProjectBalance(1).call() == total_proj1 - release_amount

    # Release remaining funds directly to owner
    remaining = contract.functions.getProjectBalance(1).call()
    initial_owner_bal = w3.eth.get_balance(donor1)
    tx_rel2 = contract.functions.releaseFunds(1).transact({"from": donor1})
    rec2 = w3.eth.wait_for_transaction_receipt(tx_rel2)
    gas_used = rec2.gasUsed * rec2.effectiveGasPrice

    assert w3.eth.get_balance(donor1) == initial_owner_bal + remaining - gas_used
    assert contract.functions.getProjectBalance(1).call() == 0

    # Project pause and reopen
    tx_pause = contract.functions.pauseProject(1).transact({"from": donor1})
    w3.eth.wait_for_transaction_receipt(tx_pause)
    p_details = contract.functions.projects(1).call()
    assert p_details[3] == 2  # PAUSED

    tx_reopen = contract.functions.reopenProject(1).transact({"from": donor1})
    w3.eth.wait_for_transaction_receipt(tx_reopen)
    p_details_reopened = contract.functions.projects(1).call()
    assert p_details_reopened[3] == 1  # OPEN

    # Close project
    tx_close = contract.functions.closeProject(1).transact({"from": donor1})
    w3.eth.wait_for_transaction_receipt(tx_close)
    p_details_closed = contract.functions.projects(1).call()
    assert p_details_closed[3] == 0  # CLOSED

def test_projectx_reverts_and_refunds(compiled_contracts, w3, accounts):
    owner = accounts[0]
    donor1 = accounts[4]
    donor2 = accounts[5]

    ProjectX = w3.eth.contract(
        abi=compiled_contracts["ProjectX"]["abi"],
        bytecode=compiled_contracts["ProjectX"]["bin"]
    )
    tx_hash = ProjectX.constructor().transact({"from": owner})
    receipt = w3.eth.wait_for_transaction_receipt(tx_hash)
    contract = w3.eth.contract(address=receipt.contractAddress, abi=compiled_contracts["ProjectX"]["abi"])

    # Attempt to create project with empty title
    with pytest.raises(Exception):
        contract.functions.createProject("", "No title").transact({"from": donor1})

    # Create project and close it
    tx_create = contract.functions.createProject("Medical Kits", "Emergency first aid").transact({"from": donor1})
    w3.eth.wait_for_transaction_receipt(tx_create)

    tx_c = contract.functions.contributeEther(1).transact({"from": donor2, "value": w3.to_wei(5, 'ether')})
    w3.eth.wait_for_transaction_receipt(tx_c)

    tx_cl = contract.functions.closeProject(1).transact({"from": donor1})
    w3.eth.wait_for_transaction_receipt(tx_cl)

    # Cannot contribute to closed project
    with pytest.raises(Exception):
        contract.functions.contributeEther(1).transact({"from": donor2, "value": w3.to_wei(1, 'ether')})

    # Contributor claims refund from closed project
    init_bal = w3.eth.get_balance(donor2)
    tx_rf = contract.functions.claimRefund(1).transact({"from": donor2})
    rec_rf = w3.eth.wait_for_transaction_receipt(tx_rf)
    gas = rec_rf.gasUsed * rec_rf.effectiveGasPrice

    assert w3.eth.get_balance(donor2) == init_bal + w3.to_wei(5, 'ether') - gas
    assert contract.functions.getContribution(1, donor2).call() == 0

    # Double refund should fail
    with pytest.raises(Exception):
        contract.functions.claimRefund(1).transact({"from": donor2})

# -------------------------------------------------------------
# Tests for MultiSigWallet
# -------------------------------------------------------------

def test_multisig_wallet_operations(compiled_contracts, w3, accounts):
    owner1 = accounts[0]
    owner2 = accounts[1]
    owner3 = accounts[2]
    recipient = accounts[6]

    MultiSigWallet = w3.eth.contract(
        abi=compiled_contracts["MultiSigWallet"]["abi"],
        bytecode=compiled_contracts["MultiSigWallet"]["bin"]
    )

    # 2-of-3 MultiSig
    owners = [owner1, owner2, owner3]
    threshold = 2
    tx_hash = MultiSigWallet.constructor(owners, threshold).transact({"from": owner1})
    receipt = w3.eth.wait_for_transaction_receipt(tx_hash)
    wallet = w3.eth.contract(address=receipt.contractAddress, abi=compiled_contracts["MultiSigWallet"]["abi"])

    assert wallet.functions.getOwners().call() == owners
    assert wallet.functions.numConfirmationsRequired().call() == 2

    # Deposit ETH into MultiSig
    deposit_amount = w3.to_wei(10, 'ether')
    tx_dep = w3.eth.send_transaction({"from": owner1, "to": wallet.address, "value": deposit_amount})
    w3.eth.wait_for_transaction_receipt(tx_dep)
    assert w3.eth.get_balance(wallet.address) == deposit_amount

    # Owner 1 submits transaction to transfer 4 ETH to recipient
    transfer_amount = w3.to_wei(4, 'ether')
    tx_sub = wallet.functions.submitTransaction(recipient, transfer_amount, b"").transact({"from": owner1})
    w3.eth.wait_for_transaction_receipt(tx_sub)

    assert wallet.functions.getTransactionCount().call() == 1
    tx_data = wallet.functions.getTransaction(0).call()
    assert tx_data[0] == recipient
    assert tx_data[1] == transfer_amount
    assert tx_data[3] is False  # executed
    assert tx_data[4] == 1      # numConfirmations (auto-confirmed by submitter owner1)

    # Owner 1 cannot confirm twice
    with pytest.raises(Exception):
        wallet.functions.confirmTransaction(0).transact({"from": owner1})

    # Cannot execute with only 1 confirmation (threshold is 2)
    with pytest.raises(Exception):
        wallet.functions.executeTransaction(0).transact({"from": owner1})

    # Owner 2 confirms
    tx_c2 = wallet.functions.confirmTransaction(0).transact({"from": owner2})
    w3.eth.wait_for_transaction_receipt(tx_c2)

    tx_data2 = wallet.functions.getTransaction(0).call()
    assert tx_data2[4] == 2

    # Now execute transaction
    init_rec_bal = w3.eth.get_balance(recipient)
    tx_exec = wallet.functions.executeTransaction(0).transact({"from": owner3})
    w3.eth.wait_for_transaction_receipt(tx_exec)

    assert w3.eth.get_balance(recipient) == init_rec_bal + transfer_amount
    assert w3.eth.get_balance(wallet.address) == deposit_amount - transfer_amount
    assert wallet.functions.getTransaction(0).call()[3] is True  # executed

    # Revoke confirmation test
    tx_sub2 = wallet.functions.submitTransaction(recipient, w3.to_wei(1, 'ether'), b"").transact({"from": owner1})
    w3.eth.wait_for_transaction_receipt(tx_sub2)
    assert wallet.functions.getTransaction(1).call()[4] == 1

    tx_rev = wallet.functions.revokeConfirmation(1).transact({"from": owner1})
    w3.eth.wait_for_transaction_receipt(tx_rev)
    assert wallet.functions.getTransaction(1).call()[4] == 0

# -------------------------------------------------------------
# Tests for FundAllocation
# -------------------------------------------------------------

def test_fund_allocation_flow(compiled_contracts, w3, accounts):
    admin = accounts[0]
    reviewer1 = accounts[1]
    reviewer2 = accounts[2]
    beneficiary = accounts[7]

    FundAllocation = w3.eth.contract(
        abi=compiled_contracts["FundAllocation"]["abi"],
        bytecode=compiled_contracts["FundAllocation"]["bin"]
    )

    reviewers = [reviewer1, reviewer2]
    threshold = 2
    tx_hash = FundAllocation.constructor(reviewers, threshold).transact({"from": admin})
    receipt = w3.eth.wait_for_transaction_receipt(tx_hash)
    fa = w3.eth.contract(address=receipt.contractAddress, abi=compiled_contracts["FundAllocation"]["abi"])

    # Deposit funds to treasury pool
    tx_d = w3.eth.send_transaction({"from": admin, "to": fa.address, "value": w3.to_wei(8, 'ether')})
    w3.eth.wait_for_transaction_receipt(tx_d)
    assert fa.functions.getAvailableBalance().call() == w3.to_wei(8, 'ether')

    # Create Crisis Relief Request
    req_amount = w3.to_wei(3, 'ether')
    tx_req = fa.functions.createRequest(
        "Ambulance Fuel Aid",
        "Urgent logistics support",
        beneficiary,
        req_amount,
        "QmXoypizjW3WknFiJnKLwHCnL72vedxjQkDDP1mXWo6uco"
    ).transact({"from": reviewer1})
    w3.eth.wait_for_transaction_receipt(tx_req)

    assert fa.functions.requestsCount().call() == 1
    req_info = fa.functions.getRequest(1).call()
    assert req_info[1] == "Ambulance Fuel Aid"
    assert req_info[3] == beneficiary
    assert req_info[4] == req_amount
    assert req_info[6] == 0  # PENDING

    # Reviewer 1 approves
    tx_a1 = fa.functions.approveRequest(1).transact({"from": reviewer1})
    w3.eth.wait_for_transaction_receipt(tx_a1)
    assert fa.functions.getRequest(1).call()[7] == 1  # approvalsCount == 1

    # Disburse should fail before threshold
    with pytest.raises(Exception):
        fa.functions.disburseRequest(1).transact({"from": admin})

    # Reviewer 2 approves
    tx_a2 = fa.functions.approveRequest(1).transact({"from": reviewer2})
    w3.eth.wait_for_transaction_receipt(tx_a2)
    assert fa.functions.getRequest(1).call()[6] == 1  # APPROVED

    # Disburse funds to beneficiary
    init_ben_bal = w3.eth.get_balance(beneficiary)
    tx_disb = fa.functions.disburseRequest(1).transact({"from": admin})
    w3.eth.wait_for_transaction_receipt(tx_disb)

    assert w3.eth.get_balance(beneficiary) == init_ben_bal + req_amount
    assert fa.functions.getRequest(1).call()[6] == 2  # DISBURSED
    assert fa.functions.totalFundsDisbursed().call() == req_amount

# -------------------------------------------------------------
# Tests for LTCIMNFT
# -------------------------------------------------------------

def test_ltcim_nft_royalties_and_transfers(compiled_contracts, w3, accounts):
    owner = accounts[0]
    artist = accounts[8]
    buyer1 = accounts[1]
    buyer2 = accounts[2]

    LTCIMNFT = w3.eth.contract(
        abi=compiled_contracts["LTCIMNFT"]["abi"],
        bytecode=compiled_contracts["LTCIMNFT"]["bin"]
    )

    tx_hash = LTCIMNFT.constructor("LTCIM Crisis Art", "LTCART").transact({"from": owner})
    receipt = w3.eth.wait_for_transaction_receipt(tx_hash)
    nft = w3.eth.contract(address=receipt.contractAddress, abi=compiled_contracts["LTCIMNFT"]["abi"])

    assert nft.functions.name().call() == "LTCIM Crisis Art"
    assert nft.functions.symbol().call() == "LTCART"

    # Mint NFT with 15% royalty (1500 basis points) for the artist
    token_uri = "ipfs://bafybeigdyrzt5sfp7udm7hu76uh7y26nf3efuylqabf3oclgtqy55fbzdi"
    tx_mint = nft.functions.mint(buyer1, token_uri, artist, 1500).transact({"from": owner})
    w3.eth.wait_for_transaction_receipt(tx_mint)

    assert nft.functions.totalSupply().call() == 1
    assert nft.functions.ownerOf(1).call() == buyer1
    assert nft.functions.tokenURI(1).call() == token_uri
    assert nft.functions.balanceOf(buyer1).call() == 1

    # Check EIP-2981 Royalty Info: 15% on a 10 ETH sale = 1.5 ETH
    sale_price = w3.to_wei(10, 'ether')
    royalty_recipient, royalty_amount = nft.functions.royaltyInfo(1, sale_price).call()
    assert royalty_recipient == artist
    assert royalty_amount == w3.to_wei(1.5, 'ether')

    # Transfer NFT from buyer1 to buyer2
    tx_appr = nft.functions.approve(buyer2, 1).transact({"from": buyer1})
    w3.eth.wait_for_transaction_receipt(tx_appr)
    assert nft.functions.getApproved(1).call() == buyer2

    tx_tr = nft.functions.transferFrom(buyer1, buyer2, 1).transact({"from": buyer2})
    w3.eth.wait_for_transaction_receipt(tx_tr)
    assert nft.functions.ownerOf(1).call() == buyer2
    assert nft.functions.balanceOf(buyer1).call() == 0
    assert nft.functions.balanceOf(buyer2).call() == 1
