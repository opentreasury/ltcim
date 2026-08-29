// SPDX-License-Identifier: MIT
pragma solidity >=0.6.0 <0.9.0;

/**
 * @title FundAllocation
 * @dev Crisis Fund Allocation & Donation Request management contract for LTCIM.
 * Handles verified beneficiary disbursements based on multi-volunteer consensus.
 */
contract FundAllocation {
    enum RequestStatus {
        PENDING,
        APPROVED,
        DISBURSED,
        REJECTED
    }

    struct DonationRequest {
        uint256 requestId;
        string title;
        string cause;
        address payable beneficiary;
        uint256 requestedAmount;
        string ipfsHash;
        RequestStatus status;
        uint256 approvalsCount;
        uint256 createdAt;
    }

    address public admin;
    uint256 public approvalThreshold;
    uint256 public requestsCount;
    uint256 public totalFundsReceived;
    uint256 public totalFundsDisbursed;

    address[] public reviewers;
    mapping(address => bool) public isReviewer;
    mapping(uint256 => DonationRequest) public requests;
    mapping(uint256 => mapping(address => bool)) public hasApproved;

    // Reentrancy guard state
    uint256 private constant _NOT_ENTERED = 1;
    uint256 private constant _ENTERED = 2;
    uint256 private _status;

    event FundsDeposited(address indexed sender, uint256 amount);
    event RequestCreated(
        uint256 indexed requestId,
        string title,
        string cause,
        address indexed beneficiary,
        uint256 requestedAmount,
        string ipfsHash
    );
    event RequestApproved(uint256 indexed requestId, address indexed reviewer, uint256 currentApprovals);
    event RequestDisbursed(uint256 indexed requestId, address indexed beneficiary, uint256 amount);
    event RequestRejected(uint256 indexed requestId, string reason);
    event ReviewerAdded(address indexed reviewer);
    event ReviewerRemoved(address indexed reviewer);
    event ThresholdUpdated(uint256 newThreshold);

    modifier nonReentrant() {
        require(_status != _ENTERED, "ReentrancyGuard: reentrant call");
        _status = _ENTERED;
        _;
        _status = _NOT_ENTERED;
    }

    modifier onlyAdmin() {
        require(msg.sender == admin, "FundAllocation: caller is not admin");
        _;
    }

    modifier onlyReviewer() {
        require(isReviewer[msg.sender] || msg.sender == admin, "FundAllocation: caller is not reviewer");
        _;
    }

    modifier requestExists(uint256 _requestId) {
        require(_requestId > 0 && _requestId <= requestsCount, "FundAllocation: request does not exist");
        _;
    }

    constructor(address[] memory _initialReviewers, uint256 _approvalThreshold) {
        require(_approvalThreshold > 0, "FundAllocation: threshold must be > 0");
        admin = msg.sender;
        _status = _NOT_ENTERED;

        for (uint256 i = 0; i < _initialReviewers.length; i++) {
            address reviewer = _initialReviewers[i];
            if (reviewer != address(0) && !isReviewer[reviewer]) {
                isReviewer[reviewer] = true;
                reviewers.push(reviewer);
                emit ReviewerAdded(reviewer);
            }
        }

        if (!isReviewer[msg.sender]) {
            isReviewer[msg.sender] = true;
            reviewers.push(msg.sender);
            emit ReviewerAdded(msg.sender);
        }

        require(_approvalThreshold <= reviewers.length, "FundAllocation: threshold exceeds reviewers count");
        approvalThreshold = _approvalThreshold;
        emit ThresholdUpdated(_approvalThreshold);
    }

    receive() external payable {
        totalFundsReceived += msg.value;
        emit FundsDeposited(msg.sender, msg.value);
    }

    function depositFunds() external payable {
        require(msg.value > 0, "FundAllocation: deposit must be > 0");
        totalFundsReceived += msg.value;
        emit FundsDeposited(msg.sender, msg.value);
    }

    function createRequest(
        string calldata _title,
        string calldata _cause,
        address payable _beneficiary,
        uint256 _requestedAmount,
        string calldata _ipfsHash
    ) external returns (uint256) {
        require(bytes(_title).length > 0, "FundAllocation: title required");
        require(_beneficiary != address(0), "FundAllocation: invalid beneficiary");
        require(_requestedAmount > 0, "FundAllocation: amount must be > 0");

        requestsCount++;
        uint256 reqId = requestsCount;

        DonationRequest storage req = requests[reqId];
        req.requestId = reqId;
        req.title = _title;
        req.cause = _cause;
        req.beneficiary = _beneficiary;
        req.requestedAmount = _requestedAmount;
        req.ipfsHash = _ipfsHash;
        req.status = RequestStatus.PENDING;
        req.approvalsCount = 0;
        req.createdAt = block.timestamp;

        emit RequestCreated(reqId, _title, _cause, _beneficiary, _requestedAmount, _ipfsHash);
        return reqId;
    }

    function approveRequest(uint256 _requestId)
        external
        onlyReviewer
        requestExists(_requestId)
    {
        DonationRequest storage req = requests[_requestId];
        require(req.status == RequestStatus.PENDING, "FundAllocation: request not in pending state");
        require(!hasApproved[_requestId][msg.sender], "FundAllocation: already approved by caller");

        hasApproved[_requestId][msg.sender] = true;
        req.approvalsCount += 1;

        emit RequestApproved(_requestId, msg.sender, req.approvalsCount);

        if (req.approvalsCount >= approvalThreshold) {
            req.status = RequestStatus.APPROVED;
        }
    }

    function disburseRequest(uint256 _requestId)
        external
        nonReentrant
        requestExists(_requestId)
    {
        DonationRequest storage req = requests[_requestId];
        require(
            req.status == RequestStatus.APPROVED || (req.status == RequestStatus.PENDING && req.approvalsCount >= approvalThreshold),
            "FundAllocation: request not approved"
        );
        require(address(this).balance >= req.requestedAmount, "FundAllocation: insufficient contract balance");

        req.status = RequestStatus.DISBURSED;
        totalFundsDisbursed += req.requestedAmount;

        emit RequestDisbursed(_requestId, req.beneficiary, req.requestedAmount);

        (bool success, ) = req.beneficiary.call{value: req.requestedAmount}("");
        require(success, "FundAllocation: disbursement failed");
    }

    function rejectRequest(uint256 _requestId, string calldata _reason)
        external
        onlyAdmin
        requestExists(_requestId)
    {
        DonationRequest storage req = requests[_requestId];
        require(req.status == RequestStatus.PENDING, "FundAllocation: request not pending");

        req.status = RequestStatus.REJECTED;
        emit RequestRejected(_requestId, _reason);
    }

    function addReviewer(address _reviewer) external onlyAdmin {
        require(_reviewer != address(0), "FundAllocation: zero address reviewer");
        require(!isReviewer[_reviewer], "FundAllocation: already a reviewer");

        isReviewer[_reviewer] = true;
        reviewers.push(_reviewer);

        emit ReviewerAdded(_reviewer);
    }

    function removeReviewer(address _reviewer) external onlyAdmin {
        require(isReviewer[_reviewer], "FundAllocation: not a reviewer");
        require(reviewers.length - 1 >= approvalThreshold, "FundAllocation: reviewers would fall below threshold");

        isReviewer[_reviewer] = false;
        for (uint256 i = 0; i < reviewers.length - 1; i++) {
            if (reviewers[i] == _reviewer) {
                reviewers[i] = reviewers[reviewers.length - 1];
                break;
            }
        }
        reviewers.pop();

        emit ReviewerRemoved(_reviewer);
    }

    function setApprovalThreshold(uint256 _newThreshold) external onlyAdmin {
        require(_newThreshold > 0 && _newThreshold <= reviewers.length, "FundAllocation: invalid threshold");
        approvalThreshold = _newThreshold;
        emit ThresholdUpdated(_newThreshold);
    }

    function getReviewers() external view returns (address[] memory) {
        return reviewers;
    }

    function getRequest(uint256 _requestId)
        external
        view
        requestExists(_requestId)
        returns (
            uint256 requestId,
            string memory title,
            string memory cause,
            address beneficiary,
            uint256 requestedAmount,
            string memory ipfsHash,
            RequestStatus status,
            uint256 approvalsCount,
            uint256 createdAt
        )
    {
        DonationRequest storage req = requests[_requestId];
        return (
            req.requestId,
            req.title,
            req.cause,
            req.beneficiary,
            req.requestedAmount,
            req.ipfsHash,
            req.status,
            req.approvalsCount,
            req.createdAt
        );
    }

    function getAvailableBalance() external view returns (uint256) {
        return address(this).balance;
    }
}
