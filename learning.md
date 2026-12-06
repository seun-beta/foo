For updating the index, we use webooks for gitea, bookstack and redmine and websocket (for mattermost)

And we also use 3 hour crawls to also catch state changes that the webhook didn't catch or if the webhook failed. 
I only reembed if data has changed such as title, content, header or ownership. I use locks to handle races and race conditions so only one thread can access the specific information at any given time. 

Some edge cases 
