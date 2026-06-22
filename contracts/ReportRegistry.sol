// SPDX-License-Identifier: MIT
pragma solidity ^0.8.19;

/**
 * ReportRegistry — on-chain anchor for AutoTrader stock selection reports
 * Deploy this identical contract on Base AND MOAC.
 */
contract ReportRegistry {

    struct Report {
        uint256 timestamp;
        string  reportDate;       // "2026-06-21"
        uint256 universeScanned;
        uint256 selectedCount;
        string  topPicks;         // JSON array string e.g. '["NVDA","MSFT","ARM"]'
        string  reportHash;       // SHA-256 of the PDF
        string  arweaveCid;       // ar://... permanent storage URI
        address submittedBy;
    }

    address public owner;
    uint256 public reportCount;
    mapping(uint256 => Report) public reports;

    // index by date string for easy lookup
    mapping(string => uint256) public reportIdByDate;

    event ReportPublished(
        uint256 indexed reportId,
        string  reportDate,
        uint256 selectedCount,
        string  reportHash,
        string  arweaveCid
    );

    modifier onlyOwner() {
        require(msg.sender == owner, "Not owner");
        _;
    }

    constructor() {
        owner = msg.sender;
    }

    function publishReport(
        string calldata reportDate,
        uint256 universeScanned,
        uint256 selectedCount,
        string calldata topPicks,
        string calldata reportHash,
        string calldata arweaveCid
    ) external onlyOwner returns (uint256 reportId) {
        reportId = ++reportCount;

        reports[reportId] = Report({
            timestamp:       block.timestamp,
            reportDate:      reportDate,
            universeScanned: universeScanned,
            selectedCount:   selectedCount,
            topPicks:        topPicks,
            reportHash:      reportHash,
            arweaveCid:      arweaveCid,
            submittedBy:     msg.sender
        });

        reportIdByDate[reportDate] = reportId;

        emit ReportPublished(reportId, reportDate, selectedCount, reportHash, arweaveCid);
    }

    function getReport(uint256 reportId) external view returns (Report memory) {
        require(reportId > 0 && reportId <= reportCount, "Report not found");
        return reports[reportId];
    }

    function getReportByDate(string calldata reportDate) external view returns (Report memory) {
        uint256 reportId = reportIdByDate[reportDate];
        require(reportId != 0, "No report for that date");
        return reports[reportId];
    }

    function getLatestReport() external view returns (Report memory) {
        require(reportCount > 0, "No reports yet");
        return reports[reportCount];
    }
}
