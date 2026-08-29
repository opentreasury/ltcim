#!/usr/bin/env python3
import subprocess
import json
import os
import sys
import time
from web3 import Web3

BUILD_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "build")
ANVIL_PATH = os.path.expanduser("~/.foundry/bin/anvil")
SOLC_PATH = os.path.expanduser("~/.solc-select/artifacts/solc-0.8.24/solc-0.8.24")
CONTRACTS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "contracts")

def ensure_build():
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
        print(f"[!] Compilation failed:\n{res.stderr}")
        sys.exit(1)

def load_contract_artifacts(contract_name):
    abi_path = os.path.join(BUILD_DIR, f"{contract_name}.abi")
    bin_path = os.path.join(BUILD_DIR, f"{contract_name}.bin")
    with open(abi_path, "r") as f:
        abi = json.load(f)
    with open(bin_path, "r") as f:
        bytecode = f.read().strip()
    return abi, bytecode

def main():
    print("[*] Compiling contracts and loading build artifacts...")
    ensure_build()
    
    port = 8560
    print(f"[*] Spawning local Anvil node on port {port}...")
    anvil_proc = subprocess.Popen(
        [ANVIL_PATH, "--port", str(port), "--accounts", "10", "--balance", "10000", "--silent"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL
    )
    time.sleep(1.0)
    
    try:
        w3 = Web3(Web3.HTTPProvider(f"http://127.0.0.1:{port}"))
        assert w3.is_connected(), "Failed to connect to Anvil node"
        accounts = w3.eth.accounts
        print(f"[+] Connected to Anvil Ethereum node. Available accounts: {len(accounts)}")
        
        # -------------------------------------------------------------
        # TEST 1: ProjectX Deployment & Lifecycle
        # -------------------------------------------------------------
        print("\n=== TEST 1: ProjectX Deployment & Lifecycle ===")
        owner = accounts[0]
        donor1 = accounts[1]
        donor2 = accounts[2]
        beneficiary = accounts[3]
        
        px_abi, px_bin = load_contract_artifacts("ProjectX")
        ProjectX = w3.eth.contract(abi=px_abi, bytecode=px_bin)
        tx_hash = ProjectX.constructor().transact({"from": owner})
        receipt = w3.eth.wait_for_transaction_receipt(tx_hash)
        contract = w3.eth.contract(address=receipt.contractAddress, abi=px_abi)
        print(f"[+] ProjectX deployed at: {contract.address}")
        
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
        print("[+] Project 1 created successfully with auto-incrementing ID")
        
        # Create Project 2 with target & deadline
        now = w3.eth.get_block('latest')['timestamp']
        future_deadline = now + 86400
        tx2 = contract.functions.createProjectWithTarget(
            "Food Drive", "Community kitchen supplies", w3.to_wei(10, 'ether'), future_deadline
        ).transact({"from": donor2})
        w3.eth.wait_for_transaction_receipt(tx2)
        assert contract.functions.projectsCount().call() == 2
        print("[+] Project 2 created with target amount and deadline")
        
        # Contribute Ether
        contrib1 = w3.to_wei(2.5, 'ether')
        tx_c1 = contract.functions.contributeEther(1).transact({"from": donor2, "value": contrib1})
        w3.eth.wait_for_transaction_receipt(tx_c1)
        
        contrib2 = w3.to_wei(1.5, 'ether')
        tx_c2 = contract.functions.contributeEther(1).transact({"from": donor2, "value": contrib2})
        w3.eth.wait_for_transaction_receipt(tx_c2)
        
        contrib3 = w3.to_wei(3.0, 'ether')
        tx_c3 = contract.functions.contributeEther(1).transact({"from": donor1, "value": contrib3})
        w3.eth.wait_for_transaction_receipt(tx_c3)
        
        total_proj1 = contrib1 + contrib2 + contrib3
        assert contract.functions.getProjectBalance(1).call() == total_proj1
        assert contract.functions.getContribution(1, donor2).call() == contrib1 + contrib2
        assert contract.functions.getContribution(1, donor1).call() == contrib3
        assert contract.functions.getContributorCount(1).call() == 2
        contributors = contract.functions.getContributors(1).call()
        assert donor2 in contributors
        assert donor1 in contributors
        print(f"[+] Contributions tracked correctly: total {w3.from_wei(total_proj1, 'ether')} ETH across 2 contributors")
        
        # Partial Release Funds to Beneficiary
        release_amount = w3.to_wei(2.0, 'ether')
        init_ben_bal = w3.eth.get_balance(beneficiary)
        tx_rel = contract.functions.releaseFunds(1, beneficiary, release_amount).transact({"from": donor1})
        w3.eth.wait_for_transaction_receipt(tx_rel)
        assert w3.eth.get_balance(beneficiary) == init_ben_bal + release_amount
        assert contract.functions.getProjectBalance(1).call() == total_proj1 - release_amount
        print(f"[+] Released {w3.from_wei(release_amount, 'ether')} ETH to beneficiary successfully")
        
        # Release remaining funds to project owner
        remaining = contract.functions.getProjectBalance(1).call()
        init_owner_bal = w3.eth.get_balance(donor1)
        tx_rel2 = contract.functions.releaseFunds(1).transact({"from": donor1})
        rec2 = w3.eth.wait_for_transaction_receipt(tx_rel2)
        gas_used = rec2.gasUsed * rec2.effectiveGasPrice
        assert w3.eth.get_balance(donor1) == init_owner_bal + remaining - gas_used
        assert contract.functions.getProjectBalance(1).call() == 0
        print(f"[+] Released remaining {w3.from_wei(remaining, 'ether')} ETH to owner successfully")
        
        # Pause, Reopen, Close
        tx_pause = contract.functions.pauseProject(1).transact({"from": donor1})
        w3.eth.wait_for_transaction_receipt(tx_pause)
        assert contract.functions.projects(1).call()[3] == 2  # PAUSED
        
        tx_reopen = contract.functions.reopenProject(1).transact({"from": donor1})
        w3.eth.wait_for_transaction_receipt(tx_reopen)
        assert contract.functions.projects(1).call()[3] == 1  # OPEN
        
        tx_close = contract.functions.closeProject(1).transact({"from": donor1})
        w3.eth.wait_for_transaction_receipt(tx_close)
        assert contract.functions.projects(1).call()[3] == 0  # CLOSED
        print("[+] Lifecycle state transitions (OPEN -> PAUSED -> OPEN -> CLOSED) verified")
        
        # -------------------------------------------------------------
        # TEST 2: ProjectX Reverts & Contributor Refunds
        # -------------------------------------------------------------
        print("\n=== TEST 2: ProjectX Reverts & Refunds ===")
        donor_rf = accounts[4]
        tx_p3 = contract.functions.createProject("Sanitation Supplies", "Hygiene packets").transact({"from": donor1})
        w3.eth.wait_for_transaction_receipt(tx_p3)
        proj3_id = 3
        
        tx_c_rf = contract.functions.contributeEther(proj3_id).transact({"from": donor_rf, "value": w3.to_wei(5, 'ether')})
        w3.eth.wait_for_transaction_receipt(tx_c_rf)
        
        tx_cl3 = contract.functions.closeProject(proj3_id).transact({"from": donor1})
        w3.eth.wait_for_transaction_receipt(tx_cl3)
        
        init_rf_bal = w3.eth.get_balance(donor_rf)
        tx_claim = contract.functions.claimRefund(proj3_id).transact({"from": donor_rf})
        rec_claim = w3.eth.wait_for_transaction_receipt(tx_claim)
        gas_rf = rec_claim.gasUsed * rec_claim.effectiveGasPrice
        assert w3.eth.get_balance(donor_rf) == init_rf_bal + w3.to_wei(5, 'ether') - gas_rf
        assert contract.functions.getContribution(proj3_id, donor_rf).call() == 0
        print("[+] Contributor refund claimed and verified on closed project")
        
        # -------------------------------------------------------------
        # TEST 3: MultiSigWallet Treasury
        # -------------------------------------------------------------
        print("\n=== TEST 3: MultiSigWallet Crisis Treasury ===")
        owner1, owner2, owner3 = accounts[0], accounts[1], accounts[2]
        recip = accounts[5]
        
        mw_abi, mw_bin = load_contract_artifacts("MultiSigWallet")
        MultiSigWallet = w3.eth.contract(abi=mw_abi, bytecode=mw_bin)
        tx_mw = MultiSigWallet.constructor([owner1, owner2, owner3], 2).transact({"from": owner1})
        rec_mw = w3.eth.wait_for_transaction_receipt(tx_mw)
        wallet = w3.eth.contract(address=rec_mw.contractAddress, abi=mw_abi)
        print(f"[+] MultiSigWallet (2-of-3) deployed at: {wallet.address}")
        
        # Fund wallet
        tx_fund = w3.eth.send_transaction({"from": owner1, "to": wallet.address, "value": w3.to_wei(10, 'ether')})
        w3.eth.wait_for_transaction_receipt(tx_fund)
        assert w3.eth.get_balance(wallet.address) == w3.to_wei(10, 'ether')
        
        # Submit transaction (transfer 4 ETH)
        tx_sub = wallet.functions.submitTransaction(recip, w3.to_wei(4, 'ether'), b"").transact({"from": owner1})
        w3.eth.wait_for_transaction_receipt(tx_sub)
        assert wallet.functions.getTransaction(0).call()[4] == 1  # auto-confirmed by submitter
        
        # Owner 2 confirms
        tx_conf = wallet.functions.confirmTransaction(0).transact({"from": owner2})
        w3.eth.wait_for_transaction_receipt(tx_conf)
        assert wallet.functions.getTransaction(0).call()[4] == 2
        
        # Execute transaction
        init_recip_bal = w3.eth.get_balance(recip)
        tx_exec = wallet.functions.executeTransaction(0).transact({"from": owner3})
        w3.eth.wait_for_transaction_receipt(tx_exec)
        assert w3.eth.get_balance(recip) == init_recip_bal + w3.to_wei(4, 'ether')
        assert w3.eth.get_balance(wallet.address) == w3.to_wei(6, 'ether')
        assert wallet.functions.getTransaction(0).call()[3] is True  # executed
        print("[+] 2-of-3 MultiSig transaction submitted, confirmed, and executed successfully")
        
        # -------------------------------------------------------------
        # TEST 4: FundAllocation Crisis Requests
        # -------------------------------------------------------------
        print("\n=== TEST 4: FundAllocation Crisis Requests ===")
        rev1, rev2 = accounts[1], accounts[2]
        ben = accounts[6]
        
        fa_abi, fa_bin = load_contract_artifacts("FundAllocation")
        FundAllocation = w3.eth.contract(abi=fa_abi, bytecode=fa_bin)
        tx_fa = FundAllocation.constructor([rev1, rev2], 2).transact({"from": owner})
        rec_fa = w3.eth.wait_for_transaction_receipt(tx_fa)
        fa = w3.eth.contract(address=rec_fa.contractAddress, abi=fa_abi)
        print(f"[+] FundAllocation deployed at: {fa.address}")
        
        # Deposit funds
        tx_fa_dep = w3.eth.send_transaction({"from": owner, "to": fa.address, "value": w3.to_wei(8, 'ether')})
        w3.eth.wait_for_transaction_receipt(tx_fa_dep)
        
        # Create request
        req_val = w3.to_wei(3, 'ether')
        tx_cr = fa.functions.createRequest(
            "Ambulance Fuel Aid", "Urgent fuel support", ben, req_val, "QmXoypizjW3WknFiJnKLwHCnL72vedxjQkDDP1mXWo6uco"
        ).transact({"from": rev1})
        w3.eth.wait_for_transaction_receipt(tx_cr)
        
        # Approve request by reviewers
        tx_ap1 = fa.functions.approveRequest(1).transact({"from": rev1})
        w3.eth.wait_for_transaction_receipt(tx_ap1)
        tx_ap2 = fa.functions.approveRequest(1).transact({"from": rev2})
        w3.eth.wait_for_transaction_receipt(tx_ap2)
        assert fa.functions.getRequest(1).call()[6] == 1  # APPROVED
        
        # Disburse
        init_ben = w3.eth.get_balance(ben)
        tx_dis = fa.functions.disburseRequest(1).transact({"from": owner})
        w3.eth.wait_for_transaction_receipt(tx_dis)
        assert w3.eth.get_balance(ben) == init_ben + req_val
        assert fa.functions.getRequest(1).call()[6] == 2  # DISBURSED
        print("[+] Crisis request approved by multi-reviewer threshold and disbursed to beneficiary")
        
        # -------------------------------------------------------------
        # TEST 5: LTCIMNFT Royalties & Transfers
        # -------------------------------------------------------------
        print("\n=== TEST 5: LTCIMNFT Royalties & Transfers ===")
        artist = accounts[7]
        buyer1 = accounts[8]
        buyer2 = accounts[9]
        
        nft_abi, nft_bin = load_contract_artifacts("LTCIMNFT")
        LTCIMNFT = w3.eth.contract(abi=nft_abi, bytecode=nft_bin)
        tx_nft = LTCIMNFT.constructor("LTCIM Crisis Art", "LTCART").transact({"from": owner})
        rec_nft = w3.eth.wait_for_transaction_receipt(tx_nft)
        nft = w3.eth.contract(address=rec_nft.contractAddress, abi=nft_abi)
        print(f"[+] LTCIMNFT deployed at: {nft.address}")
        
        # Mint with 15% royalty (1500 bps)
        uri = "ipfs://bafybeigdyrzt5sfp7udm7hu76uh7y26nf3efuylqabf3oclgtqy55fbzdi"
        tx_m = nft.functions.mint(buyer1, uri, artist, 1500).transact({"from": owner})
        w3.eth.wait_for_transaction_receipt(tx_m)
        assert nft.functions.totalSupply().call() == 1
        assert nft.functions.ownerOf(1).call() == buyer1
        assert nft.functions.tokenURI(1).call() == uri
        
        # Check EIP-2981 royalty calculation: 15% on 10 ETH = 1.5 ETH
        r_recip, r_amt = nft.functions.royaltyInfo(1, w3.to_wei(10, 'ether')).call()
        assert r_recip == artist
        assert r_amt == w3.to_wei(1.5, 'ether')
        
        # Transfer NFT
        tx_app = nft.functions.approve(buyer2, 1).transact({"from": buyer1})
        w3.eth.wait_for_transaction_receipt(tx_app)
        tx_tr = nft.functions.transferFrom(buyer1, buyer2, 1).transact({"from": buyer2})
        w3.eth.wait_for_transaction_receipt(tx_tr)
        assert nft.functions.ownerOf(1).call() == buyer2
        assert nft.functions.balanceOf(buyer1).call() == 0
        assert nft.functions.balanceOf(buyer2).call() == 1
        print("[+] LTCIMNFT minted with 15% artist royalty, EIP-2981 verified, and transferred")
        
        print("\n========================================================")
        print(">>> ALL SMART CONTRACT SUITE TESTS PASSED (100% REAL EVM) <<<")
        print("========================================================")
        
    finally:
        anvil_proc.terminate()
        anvil_proc.wait()

if __name__ == "__main__":
    main()
