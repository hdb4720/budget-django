# 1. Go to your project and check its status
Set-Location "$HOME\OneDrive\Source\Budget\Django"

git status --short --branch

# 2. Review the changes
git diff --stat
git diff --cached --stat

# 3. Stage the application changes and your ToDo file
git add -- budget
# git add -- ToDo.md

# 4. Review exactly what will be committed
git diff --cached --stat
git diff --cached --check
git status --short

# 5. Create the local checkpoint
git commit -m "<commit-message>"
    ## Example: git commit -m "Add transaction filtering, sorting, Actual links, and return navigation"

# 6. Push it to GitHub
git push origin budget-manager

# 7. Confirm the result
git status --short --branch
git log -1 --oneline



# docs checkpoint
git add -- docs/GitCheckpoint.md docs/ToDo.md
git diff --cached --stat
git commit -m "Document Git checkpoint procedure and update project roadmap"
git push origin budget-manager
