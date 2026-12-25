"""Consistent online PostgreSQL dumps streamed through authenticated encryption."""
import os
import secrets
import subprocess
import sys
from .hosted import read_secret
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

def backup(ledger_only=False):
    key=bytes.fromhex(read_secret('POWERALL_BACKUP_KEY',64).decode())
    nonce=secrets.token_bytes(12)
    encryptor=Cipher(algorithms.AES(key),modes.GCM(nonce)).encryptor()
    env=dict(os.environ,PGPASSWORD=read_secret('POWERALL_DATABASE_ADMIN_PASSWORD').decode(),PGSSLMODE=os.environ.get('POWERALL_DATABASE_SSLMODE','prefer'))
    if os.environ.get('POWERALL_DATABASE_SSLROOTCERT'):env['PGSSLROOTCERT']=os.environ['POWERALL_DATABASE_SSLROOTCERT']
    command=['pg_dump','-h',os.environ.get('POWERALL_DATABASE_HOST','database'),'-U','postgres',
        '-d',os.environ.get('POWERALL_DATABASE_NAME','powerall'),'--format=custom','--no-acl']
    command += ['--table=erasures','--data-only'] if ledger_only else ['--exclude-table=erasures']
    process=subprocess.Popen(command,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,env=env)
    output=sys.stdout.buffer
    try:
        output.write(b'POWERALL-BACKUP-1\n'+nonce)
        while chunk:=process.stdout.read(65536): output.write(encryptor.update(chunk))
        if process.wait()!=0: raise RuntimeError('PostgreSQL backup failed; discard this output.')
        output.write(encryptor.finalize());output.write(encryptor.tag);output.flush()
    finally:
        process.stdout.close()
        if process.poll() is None: process.kill();process.wait()


def verify_backup():
    """Authenticate an encrypted pg_dump stream without writing plaintext."""
    key = bytes.fromhex(read_secret('POWERALL_BACKUP_KEY', 64).decode())
    source = sys.stdin.buffer
    if source.read(18) != b'POWERALL-BACKUP-1\n':
        raise ValueError('Invalid Powerall backup header.')
    decryptor = Cipher(algorithms.AES(key), modes.GCM(source.read(12))).decryptor()
    # Retain the final 16 bytes for the GCM authentication tag.
    tail = source.read(16)
    prefix = b''
    while chunk := source.read(65536):
        block = tail + chunk
        tail = block[-16:]
        plaintext = decryptor.update(block[:-16])
        if len(prefix) < 5:
            prefix += plaintext[:5 - len(prefix)]
    decryptor.finalize_with_tag(tail)
    if prefix != b'PGDMP':
        raise ValueError('Expected a PostgreSQL custom archive.')
