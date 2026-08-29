const Migrations = artifacts.require("Migrations");
const ProjectX = artifacts.require("ProjectX");
const MultiSigWallet = artifacts.require("MultiSigWallet");
const FundAllocation = artifacts.require("FundAllocation");
const LTCIMNFT = artifacts.require("LTCIMNFT");

module.exports = async function (deployer, network, accounts) {
  // Deploy ProjectX
  await deployer.deploy(ProjectX);
  const projectXInstance = await ProjectX.deployed();

  // MultiSig initial owners and 2-of-3 threshold
  const initialOwners = [accounts[0], accounts[1] || accounts[0], accounts[2] || accounts[0]];
  const uniqueOwners = [...new Set(initialOwners)];
  const threshold = uniqueOwners.length >= 2 ? 2 : 1;

  await deployer.deploy(MultiSigWallet, uniqueOwners, threshold);
  const multiSigInstance = await MultiSigWallet.deployed();

  // FundAllocation with initial reviewers and threshold
  await deployer.deploy(FundAllocation, uniqueOwners, threshold);
  const fundAllocationInstance = await FundAllocation.deployed();

  // LTCIMNFT for crisis donation receipts and artist royalties
  await deployer.deploy(LTCIMNFT, "LTCIM Crisis NFT", "LTCIM");
  const nftInstance = await LTCIMNFT.deployed();

  console.log("Deployed ProjectX at:", projectXInstance.address);
  console.log("Deployed MultiSigWallet at:", multiSigInstance.address);
  console.log("Deployed FundAllocation at:", fundAllocationInstance.address);
  console.log("Deployed LTCIMNFT at:", nftInstance.address);
};
