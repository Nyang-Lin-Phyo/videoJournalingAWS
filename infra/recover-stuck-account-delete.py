#!/usr/bin/env python3
"""Verify a single Cognito identity and existing account-deletion marker.

Without --resume this makes READ-ONLY AWS calls. Even with --resume it only
queues cleanup for an account already in 'deleting' state; no direct data edits.
"""
import argparse
import json
import os
import re
import sys
import time

import boto3


def stop(message):
    raise SystemExit('STOP: ' + message)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--email', required=True)
    parser.add_argument('--resume',action='store_true', help='Queue existing deletion after exact identity verification')
    args=parser.parse_args()
    email=args.email.strip().casefold()
    if not re.fullmatch(r'[^@\s"\\]+@[^@\s"\\]+\.[^@\s"\\]+', email):
        stop('Invalid email')
    for k in ('AWS_ACCOUNT','AWS_REGION','JOURNAL_TABLE','USER_POOL_ID'):
        if not os.environ.get(k): stop('Missing '+k+'; source infra/.resource-ids.env')
    session=boto3.Session(region_name=os.environ['AWS_REGION'])
    actual=session.client('sts').get_caller_identity()['Account']
    if actual!=os.environ['AWS_ACCOUNT'] or actual!='456157355328':
        stop('Wrong AWS account')

    cognito=session.client('cognito-idp')
    # Input is treated only as an exact Cognito attribute to inspect. The owner ID
    # is derived from the trusted Cognito attributes, never from the supplied email.
    users=[]
    token=None
    for _ in range(20):
        kw={'UserPoolId':os.environ['USER_POOL_ID'],'Filter':f'email = "{email}"','Limit':60}
        if token: kw['PaginationToken']=token
        result=cognito.list_users(**kw)
        for user in result.get('Users',[]):
            attrs={x['Name']:x['Value'] for x in user.get('Attributes',[])}
            if attrs.get('email','').casefold()==email:
                users.append((user,attrs))
        token=result.get('PaginationToken')
        if not token: break
    else: stop('Cognito search exceeded safe pagination bound')
    if len(users)!=1:
        stop(f'Expected exactly one Cognito user for this email; found {len(users)}. No marker was changed. If zero, identity may already have been removed; inspect CloudWatch before manual action.')
    user,attrs=users[0]
    username=user.get('Username','')
    owner=attrs.get('sub','')
    if not username or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}',owner):
        stop('Cognito identity is missing trusted identifiers')
    detail=cognito.admin_get_user(UserPoolId=os.environ['USER_POOL_ID'],Username=username)
    verified={x['Name']:x['Value'] for x in detail.get('UserAttributes',[])}
    if verified.get('email','').casefold()!=email or verified.get('sub')!=owner or detail.get('Username')!=username:
        stop('Cognito identity changed during verification')
    table=session.resource('dynamodb').Table(os.environ['JOURNAL_TABLE'])
    marker=table.get_item(Key={'uploadId':f'account#{owner}'},ConsistentRead=True).get('Item')
    print('AWS account:',actual)
    print('Verified email:',email)
    print('Cognito identity: exact match verified')
    if not marker:
        print('No deletion marker found for this account; no action required by this recovery helper.')
        return
    status=marker.get('accountStatus','unknown')
    phase=marker.get('cleanupPhase','unknown')
    remaining=max(0,int(marker.get('deleteNotBefore',0))-int(time.time()))
    print('Deletion marker:',status)
    print('Cleanup phase:',phase)
    print('Signed-upload safety wait remaining (seconds):',remaining)
    if marker.get('cognitoUsername') not in (None,username):
        stop('Marker belongs to a different Cognito username')
    if status=='deleted':
        print('Cleanup has already been marked complete. Sign out and sign back in with a new account if desired.')
        return
    if status!='deleting':
        stop('Unexpected account marker status; no action performed')
    if not args.resume:
        print('READ-ONLY CHECK COMPLETE. To continue this already-requested deletion, run again with --resume after deployment.')
        return
    if os.environ.get('CONFIRM_REVERIE_RECOVER_EMAIL','').strip().casefold()!=email:
        stop('Set CONFIRM_REVERIE_RECOVER_EMAIL to the exact email being deleted')
    sqs=session.client('sqs')
    queue_name='reverie-account-deletion-'+actual
    url=sqs.get_queue_url(QueueName=queue_name,QueueOwnerAWSAccountId=actual)['QueueUrl']
    attrs=sqs.get_queue_attributes(QueueUrl=url,AttributeNames=['QueueArn'])['Attributes']
    expected=f'arn:aws:sqs:{os.environ["AWS_REGION"]}:{actual}:{queue_name}'
    if attrs['QueueArn']!=expected: stop('Queue ARN does not match expected private queue')
    sqs.send_message(QueueUrl=url,MessageBody=json.dumps({'kind':'reverie-account-delete-v1','owner':owner}),
                     DelaySeconds=min(900,remaining))
    print('SUCCESS: Resumed already-requested account deletion in the private queue.')
    print('Only the verified existing deletion marker was queued. No other account was touched.')

if __name__=='__main__':
    main()
