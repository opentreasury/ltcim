// SPDX-License-Identifier: MIT
pragma solidity >=0.6.0 <0.9.0;

/**
 * @title ProjectX
 * @dev Core smart contract for Liquidity To Crisis In Motion (LTCIM) fundraising,
 * managing relief projects, tracking contributions, and enabling safe multi-sig / owner fund releases.
 */
contract ProjectX {
    enum ProjectStatus {
        CLOSED,
        OPEN,
        PAUSED
    }

    struct Project {
        string title;
        string description;
        address payable owner;
        ProjectStatus status;
        address[] contributors;
        uint256 ethContributions;
        uint256 ethReleased;
        uint256 targetAmount;
        uint256 deadline;
    }

    // Mapping from projectId => Project struct
    mapping(uint256 => Project) public projects;

    // Mapping from projectId => contributor address => contributed amount in wei
    mapping(uint256 => mapping(address => uint256)) public projectContributions;

    // Mapping from projectId => contributor address => contribution existence
    mapping(uint256 => mapping(address => bool)) private _hasContributed;

    // Global projects counter
    uint256 public projectsCount;

    // Contract admin/owner
    address public contractOwner;

    // Reentrancy guard state
    uint256 private constant _NOT_ENTERED = 1;
    uint256 private constant _ENTERED = 2;
    uint256 private _status;

    // Events
    event ProjectCreated(string _title, uint256 indexed _projectId, address indexed _owner);
    event ProjectCreatedWithTarget(
        string _title,
        uint256 indexed _projectId,
        address indexed _owner,
        uint256 _targetAmount,
        uint256 _deadline
    );
    event ContributionsAdded(uint256 indexed _projectId, address indexed _sender, uint256 _amount);
    event FundsReleased(uint256 indexed _projectId, address indexed _recipient, uint256 _amount);
    event ProjectStatusChanged(uint256 indexed _projectId, ProjectStatus _newStatus);
    event RefundClaimed(uint256 indexed _projectId, address indexed _contributor, uint256 _amount);
    event OwnershipTransferred(address indexed previousOwner, address indexed newOwner);

    modifier nonReentrant() {
        require(_status != _ENTERED, "ReentrancyGuard: reentrant call");
        _status = _ENTERED;
        _;
        _status = _NOT_ENTERED;
    }

    modifier onlyContractOwner() {
        require(msg.sender == contractOwner, "ProjectX: caller is not contract owner");
        _;
    }

    modifier onlyProjectOwner(uint256 _projectId) {
        require(_projectId > 0 && _projectId <= projectsCount, "ProjectX: project does not exist");
        require(
            msg.sender == projects[_projectId].owner || msg.sender == contractOwner,
            "ProjectX: caller is not project owner"
        );
        _;
    }

    modifier projectExists(uint256 _projectId) {
        require(_projectId > 0 && _projectId <= projectsCount, "ProjectX: project does not exist");
        _;
    }

    constructor() {
        contractOwner = msg.sender;
        _status = _NOT_ENTERED;
        emit OwnershipTransferred(address(0), msg.sender);
    }

    /**
     * @notice Create a new fundraising project
     * @param _title The title of the crisis project
     * @param _description Detailed description of the cause/relief initiative
     * @return _projectId The ID of the created project
     */
    function createProject(string calldata _title, string calldata _description) external returns (uint256) {
        require(bytes(_title).length > 0, "ProjectX: title cannot be empty");

        projectsCount++;
        uint256 _projectId = projectsCount;

        Project storage project = projects[_projectId];
        project.title = _title;
        project.description = _description;
        project.owner = payable(msg.sender);
        project.status = ProjectStatus.OPEN;
        project.ethContributions = 0;
        project.ethReleased = 0;
        project.targetAmount = 0;
        project.deadline = 0;

        emit ProjectCreated(_title, _projectId, msg.sender);
        return _projectId;
    }

    /**
     * @notice Create a project with a target fundraising goal and deadline
     */
    function createProjectWithTarget(
        string calldata _title,
        string calldata _description,
        uint256 _targetAmount,
        uint256 _deadline
    ) external returns (uint256) {
        require(bytes(_title).length > 0, "ProjectX: title cannot be empty");
        if (_deadline > 0) {
            require(_deadline > block.timestamp, "ProjectX: deadline must be in the future");
        }

        projectsCount++;
        uint256 _projectId = projectsCount;

        Project storage project = projects[_projectId];
        project.title = _title;
        project.description = _description;
        project.owner = payable(msg.sender);
        project.status = ProjectStatus.OPEN;
        project.ethContributions = 0;
        project.ethReleased = 0;
        project.targetAmount = _targetAmount;
        project.deadline = _deadline;

        emit ProjectCreated(_title, _projectId, msg.sender);
        emit ProjectCreatedWithTarget(_title, _projectId, msg.sender, _targetAmount, _deadline);
        return _projectId;
    }

    /**
     * @notice Contribute Ether to a crisis project
     * @param _projectId The ID of the target project
     */
    function contributeEther(uint256 _projectId) external payable nonReentrant projectExists(_projectId) {
        Project storage project = projects[_projectId];
        require(project.status == ProjectStatus.OPEN, "Project is either closed or doesnt exists");
        require(msg.value > 0, "ProjectX: contribution must be greater than 0");
        if (project.deadline > 0) {
            require(block.timestamp <= project.deadline, "ProjectX: project deadline has passed");
        }

        project.ethContributions += msg.value;

        if (!_hasContributed[_projectId][msg.sender]) {
            _hasContributed[_projectId][msg.sender] = true;
            project.contributors.push(msg.sender);
        }

        projectContributions[_projectId][msg.sender] += msg.value;

        emit ContributionsAdded(_projectId, msg.sender, msg.value);
    }

    /**
     * @notice Release a specific amount of funds to a specified recipient (Project Owner or Admin)
     * @param _projectId Project ID
     * @param _recipient Recipient address
     * @param _amount Amount of wei to release
     */
    function releaseFunds(
        uint256 _projectId,
        address payable _recipient,
        uint256 _amount
    ) public nonReentrant onlyProjectOwner(_projectId) {
        require(_recipient != address(0), "ProjectX: invalid recipient");
        require(_amount > 0, "ProjectX: amount must be greater than 0");

        Project storage project = projects[_projectId];
        uint256 available = project.ethContributions - project.ethReleased;
        require(_amount <= available, "ProjectX: insufficient available funds");

        project.ethReleased += _amount;

        emit FundsReleased(_projectId, _recipient, _amount);

        (bool success, ) = _recipient.call{value: _amount}("");
        require(success, "ProjectX: ETH transfer failed");
    }

    /**
     * @notice Release all available funds for a project to the project owner
     * @param _projectId Project ID
     */
    function releaseFunds(uint256 _projectId) external nonReentrant onlyProjectOwner(_projectId) {
        Project storage project = projects[_projectId];
        uint256 available = project.ethContributions - project.ethReleased;
        require(available > 0, "ProjectX: no funds available to release");

        project.ethReleased += available;

        emit FundsReleased(_projectId, project.owner, available);

        (bool success, ) = project.owner.call{value: available}("");
        require(success, "ProjectX: ETH transfer failed");
    }

    /**
     * @notice Parameterless fallback for backwards compatibility
     */
    function releaseFunds() external pure {
        revert("ProjectX: specify projectId to release funds");
    }

    /**
     * @notice Close an active project (prevent further contributions)
     * @param _projectId Project ID
     */
    function closeProject(uint256 _projectId) external onlyProjectOwner(_projectId) {
        Project storage project = projects[_projectId];
        require(project.status != ProjectStatus.CLOSED, "ProjectX: project already closed");
        project.status = ProjectStatus.CLOSED;
        emit ProjectStatusChanged(_projectId, ProjectStatus.CLOSED);
    }

    /**
     * @notice Pause an active project
     * @param _projectId Project ID
     */
    function pauseProject(uint256 _projectId) external onlyProjectOwner(_projectId) {
        Project storage project = projects[_projectId];
        require(project.status == ProjectStatus.OPEN, "ProjectX: project not open");
        project.status = ProjectStatus.PAUSED;
        emit ProjectStatusChanged(_projectId, ProjectStatus.PAUSED);
    }

    /**
     * @notice Reopen a closed or paused project
     * @param _projectId Project ID
     */
    function reopenProject(uint256 _projectId) external onlyProjectOwner(_projectId) {
        Project storage project = projects[_projectId];
        require(project.status != ProjectStatus.OPEN, "ProjectX: project already open");
        project.status = ProjectStatus.OPEN;
        emit ProjectStatusChanged(_projectId, ProjectStatus.OPEN);
    }

    /**
     * @notice Claim a refund if a project target was not reached by deadline or was closed with unreleased funds
     * @param _projectId Project ID
     */
    function claimRefund(uint256 _projectId) external nonReentrant projectExists(_projectId) {
        Project storage project = projects[_projectId];
        bool targetFailed = (project.deadline > 0 &&
            block.timestamp > project.deadline &&
            project.ethContributions < project.targetAmount);
        bool projectClosed = (project.status == ProjectStatus.CLOSED);
        require(targetFailed || projectClosed, "ProjectX: project not eligible for refunds");

        uint256 contributed = projectContributions[_projectId][msg.sender];
        require(contributed > 0, "ProjectX: no contributions to refund");

        uint256 totalContributions = project.ethContributions;
        uint256 totalReleased = project.ethReleased;
        uint256 available = totalContributions > totalReleased ? totalContributions - totalReleased : 0;
        require(available > 0, "ProjectX: no funds remaining in project pool");

        uint256 refundAmount = (contributed * available) / totalContributions;
        if (refundAmount > contributed) {
            refundAmount = contributed;
        }
        if (refundAmount > available) {
            refundAmount = available;
        }

        projectContributions[_projectId][msg.sender] = 0;
        project.ethReleased += refundAmount;

        emit RefundClaimed(_projectId, msg.sender, refundAmount);

        (bool success, ) = msg.sender.call{value: refundAmount}("");
        require(success, "ProjectX: refund transfer failed");
    }

    /**
     * @notice Transfer ownership of the contract
     */
    function transferContractOwnership(address newOwner) external onlyContractOwner {
        require(newOwner != address(0), "ProjectX: new owner is zero address");
        emit OwnershipTransferred(contractOwner, newOwner);
        contractOwner = newOwner;
    }

    /**
     * @notice Backward-compatible view function for project details
     */
    function getProjectDetails(uint256 _projectId)
        public
        view
        projectExists(_projectId)
        returns (string memory, string memory, address, uint8, uint256)
    {
        Project storage p = projects[_projectId];
        return (p.title, p.description, p.owner, uint8(p.status), p.ethContributions);
    }

    /**
     * @notice Get list of all contributor addresses for a project
     */
    function getContributors(uint256 _projectId)
        external
        view
        projectExists(_projectId)
        returns (address[] memory)
    {
        return projects[_projectId].contributors;
    }

    /**
     * @notice Get contributor count for a project
     */
    function getContributorCount(uint256 _projectId) external view projectExists(_projectId) returns (uint256) {
        return projects[_projectId].contributors.length;
    }

    /**
     * @notice Get contribution made by a specific address to a project
     */
    function getContribution(uint256 _projectId, address _contributor)
        external
        view
        projectExists(_projectId)
        returns (uint256)
    {
        return projectContributions[_projectId][_contributor];
    }

    /**
     * @notice Get remaining unreleased balance for a project
     */
    function getProjectBalance(uint256 _projectId) external view projectExists(_projectId) returns (uint256) {
        return projects[_projectId].ethContributions - projects[_projectId].ethReleased;
    }
}
