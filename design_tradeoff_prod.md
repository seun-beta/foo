## Design decisions
1. I Built on the Mattermost Agents plugin and I added a small patch. It already gives bots, the LLM loop, Accept/Reject form and the asker's identity. 
2. I implemented Self-service and handoffs `@assistant` works everywhere and hands actions to the right team's coworker in the same thread. Any team can make it's own coworker with `/coworker` command in a minute.  
3. I made sure all operations that run were operations that the user can normally do. So even tools run as the person asking. I made sure to implement strong RBAC on the system by scoping every request to your own allowed list of operations. A bot can never do anyting you can't normally do by yourself. If you can't write or view something, your bot can't do the same. 
4. I made sure to use code to enforce permissions. I passed permissions around using code. I also used classifiers to classify malisious action. 
5. I implemented event driven updates using Webhooks for bookstack, redmine, gitea and the websocket update for mattermost. I also added crawls to find informaton in case if webhook updates are lost.

## Trade-offs
1. I used a plugin in mattermost over my own bit because it was going to make the work easier and I won't need to reinvent the wheel. I also decided to do it because of Krakens culture of being a pirate. 
2. I implemented a go plugin to make sure I had access to beter tracing and I could also fetch user channcels and implement RBAC better. 
3. I implemented admin impersonation so request perform actions using the user's scope that the admin credentails fetches. I didn't implement OAuth which would be better since the user would have it's own credentails and with their own scope. 

4. I impelemeted my own index over live search because it'll give me embedding capability and it's also faster. What I gave up was a drift between sync for example if a webhook goes down and the crawl isn't run yet, I can have stale data. 
5. I added a Accept model for every write so there's always human in the loop so you need to approve. this can cause friction in teams that need autonomous  agents. coworker.

## Production
1. I'll implement per-user OAuth everywhere, with the MCP servers as OAuth resource servers so each user has actual scoping access and I won't be using admin impersonation. 
2. I'll stop using the go plugin and get the patch merged into mattermost. 
3. I'll implement auto-approve per coworker for some tools so we can then have fully autonomous bots like Auto mode in Claude code.

4. I'l functionality to handle even more plugins so beyond bookstack, redmine and gitea, user's can add Pagerduty, linear, sap integrations and also handle integrations there. 
5. I'll make sure evals block bad changes so every change runs through evals and if evals are poor, then the code doesn't go to prod. 

I'll skip threads (or rank them low) when the root post @mentions a coworker and no human has replied. Once a person answers in the thread, it becomes real knowledge again and should be indexed normally.

I'll make some channels non indexable and knowldege docs non indexable setting by admin so not everythign can be seen by the bot. 

I would add configuration to edit coworkers and expand their scope. I didn't do that here. 

An edit: Gitea and Redmine lag for when you remove and restore access. 