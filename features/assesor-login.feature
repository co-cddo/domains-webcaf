Feature: Assessor can log in and view assessments


  Background:
    Given Organisation "Ministry of Agriculture" of type "ministerial-department" exists with systems "System 1, System 2, System 3"
    And the user "test_assessor@example.com" exists
    And the application is running
    And cookies have been "accepted"
    And User "test_assessor@example.com" has the profile "Independent assurance reviewer" assigned in "Ministry of Agriculture"



  Scenario: Assessor can log in and see their account page
    Given Think time 1 seconds
    And the user signs in with One Login as "test_assessor@example.com"
    Then they should see page title "My account - test_assessor Review a WebCAF self-assessment - Assess and manage your council's cyber resilience - GOV.UK"
    And text with "Logged in as:"
    And text with "Role:"
    And text with "Organisation:"
    And link with text "Change"
    And text with "You are reviewing WebCAF self-assessments completed by"
    And they should see a table with header "System name and reference"
    And they should see a table with header "Sent for review"
    And they should see a table with header "Review type"
    And they should see a table with header "Review status"
    And they should see a table with header "Action"


  Scenario: Assessor sees an enhanced submitted assessment on login
    Given there is a "enhanced" profile assessment  for "System 1", "Ministry of Agriculture", for the period "current" in "submitted" status and data "alice_completed_assessment.json"
    And the user signs in with One Login as "test_assessor@example.com"
    And Think time 1 seconds
    Then they should see page title "My account - test_assessor Review a WebCAF self-assessment - Assess and manage your council's cyber resilience - GOV.UK"
    And they should see a table with header "Sent for review"
    And they should see a table with header "Review status"
    And they should see a table including value "System 1"
    And they should see a table including value "To do"
