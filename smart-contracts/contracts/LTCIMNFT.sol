// SPDX-License-Identifier: MIT
pragma solidity >=0.6.0 <0.9.0;

/**
 * @title LTCIMNFT
 * @dev ERC-721 compatible Non-Fungible Token contract with royalty support (EIP-2981 compatible)
 * for LTCIM crisis fundraisers, social activist artwork, and donor proof-of-contribution badges.
 */
contract LTCIMNFT {
    string public name;
    string public symbol;

    address public owner;
    uint256 public totalSupply;

    // Token ID to owner address
    mapping(uint256 => address) private _owners;
    // Owner address to token count
    mapping(address => uint256) private _balances;
    // Token ID to approved address
    mapping(uint256 => address) private _tokenApprovals;
    // Owner to operator approvals
    mapping(address => mapping(address => bool)) private _operatorApprovals;
    // Token ID to URI
    mapping(uint256 => string) private _tokenURIs;

    // Royalty info: Token ID => (Receiver, Royalty Fraction in basis points, e.g. 1500 = 15%)
    struct RoyaltyInfo {
        address recipient;
        uint96 royaltyFraction; // basis points (10000 = 100%, 1500 = 15%)
    }
    mapping(uint256 => RoyaltyInfo) public royalties;

    event Transfer(address indexed from, address indexed to, uint256 indexed tokenId);
    event Approval(address indexed owner, address indexed approved, uint256 indexed tokenId);
    event ApprovalForAll(address indexed owner, address indexed operator, bool approved);
    event NFTMinted(address indexed recipient, uint256 indexed tokenId, string tokenURI, address royaltyRecipient, uint96 royaltyFraction);
    event RoyaltyPaid(uint256 indexed tokenId, address indexed recipient, uint256 amount);

    modifier onlyOwner() {
        require(msg.sender == owner, "LTCIMNFT: caller is not owner");
        _;
    }

    constructor(string memory _name, string memory _symbol) {
        name = _name;
        symbol = _symbol;
        owner = msg.sender;
    }

    function balanceOf(address _tokenOwner) external view returns (uint256) {
        require(_tokenOwner != address(0), "LTCIMNFT: address zero is not a valid owner");
        return _balances[_tokenOwner];
    }

    function ownerOf(uint256 _tokenId) public view returns (address) {
        address tokenOwner = _owners[_tokenId];
        require(tokenOwner != address(0), "LTCIMNFT: invalid token ID");
        return tokenOwner;
    }

    function tokenURI(uint256 _tokenId) external view returns (string memory) {
        require(_owners[_tokenId] != address(0), "LTCIMNFT: URI query for nonexistent token");
        return _tokenURIs[_tokenId];
    }

    function mint(
        address _to,
        string calldata _uri,
        address _royaltyRecipient,
        uint96 _royaltyBasisPoints
    ) external onlyOwner returns (uint256) {
        require(_to != address(0), "LTCIMNFT: mint to zero address");
        require(_royaltyBasisPoints <= 10000, "LTCIMNFT: royalty cannot exceed 100%");

        totalSupply++;
        uint256 newTokenId = totalSupply;

        _owners[newTokenId] = _to;
        _balances[_to] += 1;
        _tokenURIs[newTokenId] = _uri;

        if (_royaltyRecipient != address(0)) {
            royalties[newTokenId] = RoyaltyInfo({
                recipient: _royaltyRecipient,
                royaltyFraction: _royaltyBasisPoints
            });
        }

        emit Transfer(address(0), _to, newTokenId);
        emit NFTMinted(_to, newTokenId, _uri, _royaltyRecipient, _royaltyBasisPoints);

        return newTokenId;
    }

    function approve(address _to, uint256 _tokenId) external {
        address tokenOwner = ownerOf(_tokenId);
        require(_to != tokenOwner, "LTCIMNFT: approval to current owner");
        require(
            msg.sender == tokenOwner || _operatorApprovals[tokenOwner][msg.sender],
            "LTCIMNFT: approve caller is not owner nor approved operator"
        );

        _tokenApprovals[_tokenId] = _to;
        emit Approval(tokenOwner, _to, _tokenId);
    }

    function getApproved(uint256 _tokenId) public view returns (address) {
        require(_owners[_tokenId] != address(0), "LTCIMNFT: approved query for nonexistent token");
        return _tokenApprovals[_tokenId];
    }

    function setApprovalForAll(address _operator, bool _approved) external {
        require(_operator != msg.sender, "LTCIMNFT: approve to caller");
        _operatorApprovals[msg.sender][_operator] = _approved;
        emit ApprovalForAll(msg.sender, _operator, _approved);
    }

    function isApprovedForAll(address _tokenOwner, address _operator) external view returns (bool) {
        return _operatorApprovals[_tokenOwner][_operator];
    }

    function transferFrom(address _from, address _to, uint256 _tokenId) public {
        require(_isApprovedOrOwner(msg.sender, _tokenId), "LTCIMNFT: caller is not token owner or approved");
        require(_owners[_tokenId] == _from, "LTCIMNFT: transfer from incorrect owner");
        require(_to != address(0), "LTCIMNFT: transfer to zero address");

        // Clear approval
        _tokenApprovals[_tokenId] = address(0);

        _balances[_from] -= 1;
        _balances[_to] += 1;
        _owners[_tokenId] = _to;

        emit Transfer(_from, _to, _tokenId);
    }

    /**
     * @notice EIP-2981 standard royalty info query
     */
    function royaltyInfo(uint256 _tokenId, uint256 _salePrice)
        external
        view
        returns (address receiver, uint256 royaltyAmount)
    {
        require(_owners[_tokenId] != address(0), "LTCIMNFT: query for nonexistent token");
        RoyaltyInfo storage info = royalties[_tokenId];
        if (info.recipient == address(0)) {
            return (address(0), 0);
        }
        uint256 amount = (_salePrice * info.royaltyFraction) / 10000;
        return (info.recipient, amount);
    }

    function _isApprovedOrOwner(address _spender, uint256 _tokenId) internal view returns (bool) {
        address tokenOwner = ownerOf(_tokenId);
        return (_spender == tokenOwner || getApproved(_tokenId) == _spender || _operatorApprovals[tokenOwner][_spender]);
    }
}
