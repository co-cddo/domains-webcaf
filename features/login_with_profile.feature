Feature: User login with a profile


  Background:
    Given Organisation "Ministry of Agriculture" of type "ministerial-department" exists with systems "System 1, System 2, System 3"
#    Database does not store the passwords
    And the user "admin@example.gov.uk" exists
    And User "admin@example.gov.uk" has the profile "GovAssure lead" assigned in "Ministry of Agriculture"

  Scenario Outline: Valid user logs in <user_name>
    Given the application is running
    And cookies have been "accepted"
    And Think time 1 seconds
    When the user signs in with One Login as "<user_name>"
    Then they should see page title "<page_title>"
    And page contains text "<page_text>" in header
    Examples:
      | user_name            | page_title                                                                       | page_text                     |
      | admin@example.gov.uk | GovAssure lead - My account - admin - Assess and manage your council's cyber resilience - GOV.UK | My GovAssure lead account     |
